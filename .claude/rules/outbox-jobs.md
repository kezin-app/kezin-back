# Outbox, Subscribers And Jobs

- `platform` is the owner name for non-module tables, jobs and subscribers (`platform.purge_idempotency_keys`, `platform.dispatcher`); `common` is the error-registry owner name from the contract.
- Cross-module reactions and delayed work go through the transactional outbox and the procrastinate worker. There is no second job system, no in-process scheduler in the API, and no direct call from one module into another module's reaction.
- The API process never imports `psycopg` or `procrastinate` and never opens a job-queue connection. Only the worker loads `app/worker.py`, `app/core/jobs.py` and `app/core/outbox/dispatcher.py`.

## Emitting an event

- A module declares each event it emits as an `EventDefinition(name, version)` from `app/common/events/envelope.py`. The name is `<module>.<entity>.<past_verb>` and only the module in the first segment declares it. The definitions are listed in `MODULE_EVENTS` in `app/core/dependencies.py`.
- A use case emits through the `EventOutbox` contract (`app/common/events/outbox.py`), wired by `get_event_outbox`, on the same `AsyncSession` as its business writes: `await outbox.emit(DomainEvent(name=..., aggregate_id=..., payload=...))`.
- Emitting only inserts an `outbox_events` row. It never commits and never defers a job; the use case commits once, and a rollback leaves no row.
- The store assigns the envelope: `outbox_id`, `occurred_at`, `aggregate_type` (the entity segment) and `aggregate_seq`, unique and increasing per aggregate. Never call the envelope id `event_id`.
- Payloads carry ids, enums and times. No secrets, tokens, phones, localized texts or exact private addresses. A changed meaning or a removed field is a new version.
- Payload values are stored as JSON. The store converts ids and times at emit time: `UUID` to its string, an aware `datetime` to ISO 8601 in UTC, a `date` to ISO 8601. A subscriber therefore receives text and parses it. Any other non-JSON value (bytes, sets, objects, a naive `datetime`, NaN) raises `InvalidPayloadError` in the emitting transaction.
- `occurred_at` and `aggregate_seq` are assigned under a per-aggregate lock, so within one aggregate a later sequence never has an earlier time.
- Emitting an event that is not registered raises `UnregisteredEventError`.

## Subscribing

- A reaction is a `Subscriber` (`app/common/events/subscriber.py`) with a stable `name` (`<module>.<reaction>`), an `event_name` and an `event_version`, implementing `handle(event, session)`. It is returned by `build_subscribers()` in `app/core/dependencies.py` and nowhere else.
- A module subscriber is declared in `app/modules/<module>/application/subscribers.py` as a factory that takes the repository factory and returns the `Subscriber`; its `handle` calls one use case. `build_subscribers()` builds it with the concrete repository, the same way `build_module_jobs()` builds the factories of `application/jobs.py`.
- `handle` applies its effect on the given session and does not commit. The worker commits the effect and the `event_inbox` row together; a repeated delivery finds the inbox row and skips the effect. Never keep a second deduplication store.
- The worker commits a delivery and a job through `SqlAlchemyUnitOfWork`, so an after-commit callback registered on the given session (`app/common/after_commit.py`, for example the authorization-version write of a status change) runs once that commit succeeded. A failed effect or commit drops it.
- Delivery is at-least-once and FIFO per (subscriber, aggregate). Do not track sequence numbers for ordering; a projection may store the last `aggregate_seq` for its own needs.
- Renaming a subscriber re-delivers past events to it: the name is the inbox key and part of the delivery locks.
- A failing delivery is retried with exponential backoff (2 s doubling, capped at 5 minutes). The 10th failed attempt writes `outbox_dead_letters`, logs ERROR with `outbox_id` and subscriber, and stops; later events of that aggregate are then delivered.
- A delivery no retry can fix (the subscriber is no longer registered, the outbox row is gone) is dead-lettered on its first attempt.
- A dead letter stores the error type only, never the error text.
- A duplicate subscriber name or a subscriber for an unregistered event stops the API and the worker at startup.

## Jobs

- A job is a `JobDefinition(name, handler, cron=None)` (`app/common/events/jobs.py`) named `<module>.<job>`, declared once in its owner's package and listed in `JOBS` in `app/worker.py`. `cron` (UTC) makes it periodic.
- A module job that needs its repositories is declared in `app/modules/<module>/application/jobs.py` as a factory taking the repository factory; `build_module_jobs()` in `app/core/dependencies.py` builds it with the concrete repository and `JOBS` lists that tuple.
- A handler is `async def handler(session, args)`. The worker runs it in one transaction and commits. It re-reads the current facts and returns without effect when they no longer apply.
- A job that must not lose the whole run to one failing item (`users.process_account_deletions`) lists its work on the given session, ends that transaction, and handles every item in a session of its own on the same engine (`async_sessionmaker(session.bind, ...)`), committed through the unit of work. A failed item is rolled back, logged at ERROR and left for the next run.
- The worker has no request and no `app.state`. A job or subscriber that needs Redis takes `get_worker_access_state_store()` (and `get_worker_session_service(...)`) from `app/core/dependencies.py`: one client for the worker (`app/core/redis.py`), opened on first use and closed with the worker runtime.
- A job that writes or deletes objects in the S3 store takes `get_worker_object_storage()` from `app/core/dependencies.py` (`WorkerObjectStorage` in `app/core/storage.py`) and opens one client for its run with `async with storage.open() as store:`; a client that cannot be created is `DependencyUnavailableError`.
- A job that must keep a write when a dependency is down (the `attempts` count of `users.build_data_export`) does not raise: a raised error rolls its transaction back. It records the failure, requests itself again through the outbox with `schedule_at` after its own backoff and a queueing-lock version of its next attempt (`attempts + 1`, never the lock of the run that requests it), and returns normally; it stops and logs at ERROR after its own attempt limit.
- Job args follow the payload rule: values are stored as JSON, ids and times are converted to text. Arg keys are Python identifiers. `timestamp` and `outbox_id` are reserved: the worker passes the tick of a periodic run as `timestamp` and keeps the job request's `outbox_id` for itself.
- A failing job is retried like a delivery: exponential backoff, 10 attempts. After the last attempt the job is closed as `failed` and logged at ERROR with its name. If an outbox job request asked for it, an `outbox_dead_letters` row is written with the job name in `subscriber` and `job:<module>.<job>` in `name`. A handler must therefore be safe to run again.
- A use case never defers a job. It writes a job request in its transaction: `await outbox.request_job(JobRequest(job_name=..., args=..., schedule_at=..., queueing_lock=...))`. The dispatcher defers it for `schedule_at`.
- `queueing_lock` is `<module>.<job>:<entity_id>:<scheduled time or version>`: a reschedule is a new request, and a duplicate of a request still in the queue is dropped.
- A job request or an event with an unregistered name, and a row whose deferral fails for any reason other than a taken queueing lock, is written to `outbox_dead_letters` by the dispatcher (subscriber `platform.dispatcher`) and logged at ERROR. The rest of the batch is dispatched.
- `make job-run NAME=<module>.<job>` queues one run of a declared job; the worker runs it.

## Dispatch order and retention

- The dispatcher claims only the first undispatched row of each aggregate, so a later event is deferred after the earlier one is committed as dispatched. This is what keeps delivery FIFO with several dispatchers.
- Nothing purges `outbox_events`, `event_inbox` or `outbox_dead_letters` yet. A future retention purge must keep `aggregate_seq` increasing per aggregate: the next number is the highest stored one plus one, so the newest row of every aggregate has to stay (or the last number be kept elsewhere). It must also keep an `event_inbox` row for as long as its delivery job can still run.

## Worker health

- The worker's health check (`python -m app.worker health`) passes when the heartbeat file was refreshed in the last 30 seconds. The file is refreshed after each dispatcher poll that reached PostgreSQL, and only while the procrastinate worker is running. It is deleted at start, so a restarted worker is unhealthy until its first poll.
- A failed dispatcher batch or stalled-job check is logged and retried on the next round; it does not stop the worker.
- The worker opens at most `2 x WORKER_CONCURRENCY + 5` PostgreSQL connections.

## Schema

- procrastinate's schema is applied only by Alembic. A revision executes the copy of the pinned version's SQL in `migrations/sql/`; nothing calls `apply_schema` at runtime.
- Upgrading the procrastinate pin adds its migration SQL as a new copy and a new revision. The earlier revision and its SQL copy never change.
- procrastinate's tables are named in `migrations/third_party.py`; no model maps them.

## Tests

- Demonstration events, subscribers and jobs live only under `tests/`; none ships in `app/`.
- Delivery behaviour (single effect, ordering, dead letters, job requests) is covered by integration tests that run the real worker in-process (`tests/outbox_harness.py`).
