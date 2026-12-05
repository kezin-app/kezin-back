# Project structure outside modules

The layout inside `app/modules/<module>/` is in `module-structure.md`.

## Top level

```text
app/
  main.py        # API process
  worker.py      # worker process; the only place that registers jobs
  core/
  common/
  modules/
tests/
```

## `app/core`: application-wide setup

`core` holds settings, database, Redis, security, logging, telemetry, middleware, the outbox runtime and the composition root. It may wire concrete implementations together. It holds no business logic.

```text
app/core/
  config.py
  database.py
  redis.py
  security.py
  authentication.py      # user and role dependencies; applies the restricted-session gate
  idempotency.py
  storage.py
  health.py
  logging.py
  telemetry.py
  middleware.py
  error_registry.py      # merges every module's ERROR_STATUS map at startup
  dependencies.py        # composition root; lists events and subscribers
  jobs.py
  outbox/
    models.py  store.py  inbox.py  plan.py  dispatcher.py  delivery.py  dead_letters.py
  integrations/
    providers.py         # selects a vendor implementation by *_PROVIDER
    fakes/
      sms.py  push.py  geocoding.py  masking.py
```

- `app/core/dependencies.py` binds every cross-module port to its implementation.
- `AccountReader` and `AccountMergeService` are bound to the users implementations over account holds, and `PersonReader` to the users reader over profiles (avatars through `MediaReader`). `ConsentStatusReader` is bound to the users reader over the consent records.
- `WorkingDayCalendarReader` and `AppConfigReader` are bound to the app_configs readers over the request session; a job or subscriber builds the working-day reader over its own session through `get_working_day_calendar_reader(session)`.
- `PersonalDataExportProvider` (contract owned by users) has one implementation per contributing module. A module adds its provider to `get_export_providers()` and its name to `EXPECTED_EXPORT_MODULES` in its own epic; `build_export_providers()` binds them as a mapping keyed by `module`, and the API and the worker refuse to start while an expected module has no provider, a module is bound twice or a provider is named `users`. Both are empty until the first implementer's epic.
- The ports users consumes from owners that are not built yet (reports, events, participations) are bound to interim adapters in `app/modules/users/infrastructure/integrations/`. Their docstrings start with `INTERIM (epic 3):` and name the owner; each answers truthfully for a module that does not exist and reads no other module's tables; the methods users never calls raise `NotImplementedError` naming the owner's epic. The owner's epic rebinds the port and deletes the adapter. `CatalogReader` is bound to the catalogs reader over the catalog tables; `seed/catalogs` is read by the catalogs migrations only. `MediaReader` is bound to the media reader over the media tables (`app/modules/media/public/image_reader.py`). `EventActivityReader` (owner events) is bound to the `INTERIM (epic 4)` adapter in `app/modules/catalogs/infrastructure/integrations/` that counts no events; places reuse it, and the events epic rebinds the port and deletes it. `EventReader`, `OrganizerEventStatsReader` and `EventActivityReader` (owner events) are bound to the events readers over the events tables (`app/modules/events/public/`); no interim adapter of them remains. `AttendanceRecordReader`, `AttendanceStatsReader` and `AttendanceMetricsReader` (owner attendances) are bound to the attendances readers over the attendances tables (`app/modules/attendances/public/`); no interim adapter of them remains. `ChatUnreadReader` (owner chats) is bound to the chats reader over the chats tables (`app/modules/chats/public/chat_unread_reader.py`, blocked authors through `BlockReader`); no interim adapter of it remains.
- `app/modules/reports` owns the 11 `report_*`, `moderation_action`, `automated_decision` and `stop_word` tables (migration `0024_reports_schema`) and the pure rules in `domain/rules/` (category matrix, default severity, deadlines, retention, case number). Foreign keys stay inside the module. It serves the 8 app operations of `reports.yaml` (`/v1/reports`, `/v1/appeals`) and its six jobs (`close_answered_cases`, `dispatch_moderation_actions`, `finalize_photo_decisions`, `expire_automated_decisions`, `flag_case_deadlines`, `purge_retained_cases`); `open_case`, `close_case` and `create_moderation_action` in `application/operations/` are the only code that inserts or closes cases and actions. Its `public/` readers and services bind `TextScreeningService`, `AutomatedDecisionService`/`Reader`, `ModerationRestrictionReader`, `OpenMattersReader` and the personal data export; no `INTERIM (epic 10)` stand-in remains: the `message` target and `ChatMessageReader` are bound to the chats readers (`app/modules/chats/public/message_moderation_target_reader.py`, `chat_message_reader.py`; story 19-10). The stop-word list is cached per process (`memory_stop_word_cache.py`, not an interim adapter).
- `app/modules/blocks` owns the `block` table (migration `0026_blocks_schema`, no foreign key; `blocker_id` and `blocked_id` belong to users) and answers `BlockReader` from `public/block_reader.py`, bound in `app/core/dependencies.py` over the request session. A block is one-directional (`blocks.md` §1.1); blocks applies no effect itself and never reveals a block or unblock to the blocked user.
- `app/modules/notifications` owns the eight `notification*` tables (migration `0035_notifications_schema`, foreign keys only inside the module) and builds one `NotificationDeps` bundle in `app/core/dependencies.py` (`build_notification_deps`) for its subscribers and jobs, which live in the packages `application/subscribers/` and `application/jobs/`. `EmailProvider` (`app/common/integrations/email.py`, setting `EMAIL_PROVIDER`, only the logging fake) delivers staff-alert e-mail. Its consumed-event placeholders for chats, plans, incidents and the participations request events are `app/common/contracts/<owner>_events.py`; the owner epic takes them over.
- `app/modules/incidents` (admin only) owns `incidents`, `incident_steps`, `incident_user_notices` and `incident_counter` (migration `0039_incidents_schema`, foreign keys only inside the module); database triggers keep incident entries from being edited or deleted (business columns fixed, `status` and `classification` forward only, other lifecycle columns set once, steps and notices append-only except the D-27 erasure of notice `user_ids`). It serves the 7 admin operations of `incidents.admin.yaml` (`/v1/admin/incidents`, roles `super_admin` and `admin`; every write audited) and its two jobs `incidents.flag_deadlines` (75 % and overdue staff alerts) and `incidents.erase_notice_recipients` (D-27 erasure of notice `user_ids`). `IncidentNoticeService` is bound to the real notifications adapter `NotificationsIncidentNoticeService` (story 20-12); no `INTERIM (epic 23)` adapter remains.

## `app/common`: building blocks that modules import

`common` holds only reusable cross-module code. It holds no module-specific business logic.

```text
app/common/
  clock.py               # utc_now() and the Clock type; the only clock function
  client_limits.py       # CLIENT_LIMITS: the BRQ-confirmed AppConfigLimits constants (D-29)
  after_commit.py        # after-commit callbacks; the authorization-version write after commit
  json_text.py
  contracts/             # ports between modules, one file per capability
    identity.py  sessions.py  access_tokens.py  active_users.py  accounts.py
    consents.py  account_merge.py  people.py  media.py
    catalogs.py  legal_documents.py  text_screening.py  open_matters.py
    automated_decisions.py  blocks.py  organizer_event_stats.py  event_facts.py
    event_membership.py  reliability.py  attendance_stats.py  working_days.py  app_config.py
    feed_preferences.py  personal_data_export.py
  admin/                 # admin kit: principal, roles, staff_idempotent, audit_write/audit_access, paging, setup_link
  authorization/
    entities.py  enums.py  exceptions.py  repositories.py
    redis_store.py  restricted_session.py  restriction.py  staff_guard.py
  exceptions/
    base.py  handlers.py  registry.py
  localization/
    service.py  locale_resolver.py
    translations/
      en.json  ru.json  kk.json
  responses/
    error_response.py  success_response.py  person_ref.py  catalog_item.py  address.py
  pagination/
    exceptions.py  schemas.py  sqlalchemy.py  utils.py
  idempotency/
    completion.py  dependency.py  entities.py  exceptions.py  hashing.py
    models.py  openapi.py  purge.py  responses.py  store.py
  integrations/          # vendor ports: SMS, push, geocoding
    sms.py  push.py  geocoding.py
  rate_limit/
    dependency.py  exceptions.py  hashing.py  store.py
  events/
    envelope.py  outbox.py  subscriber.py  jobs.py  json_safe.py  registry.py
```

- Cross-module ports (AD-3) live in `app/common/contracts/<capability>.py`, one file per capability, copied verbatim from the port registry `_ports.md`: a `Protocol` plus frozen dataclass value types and the exceptions the port may raise. Each file's docstring names its owner module. A new or changed port follows `_ports.md` verbatim; the registry wins over a module data model.
- Vendor ports live in `app/common/integrations`. Their implementations, including the development and test fakes, live in `app/core/integrations`, until a module owns its own adapter.
- Request rate limits live in `app/common/rate_limit`: `store.py` (rolling-window counters in Redis, one atomic Lua script per request, fail closed), `hashing.py` (`IdentifierHasher`, HMAC-SHA-256 under `AUTH_IDENTIFIER_HMAC_KEY` for every IP, phone or `X-Client-Instance` value that appears in a Redis key), `dependency.py` (the guest limit) and `exceptions.py` (`RATE_LIMITED` with `retry_at`). `app/core/security.py` composes them into `guest_rate_limit(...)` for routes; follow `fastapi-routes.md`. Module-specific limits (the SMS code limits of auth) stay in the owning module and reuse `IdentifierHasher`.
- There is no generic permissions package in `app/common`.
- Writes to Redis that must follow the database (the authorization version, retro X6) are registered with `register_after_commit(session, callback)` from `app/common/after_commit.py`; `SqlAlchemyUnitOfWork.commit` runs them after a successful commit and logs a failing one at WARNING, and a rollback or a failed commit drops them. `register_authorization_version_write` (and `write_authorization_version` for a caller that commits itself) is the one authorization-version write; a failure logs `authorization_version_write_failed` at WARNING.
- Code that needs the current time takes a `Clock` parameter that defaults to `utc_now`, both from `app/common/clock.py`. Never define another `utc_now()`.
- An operation reads the clock once, at its start, and passes that value to every step (writes, events, deadlines). Two clock reads inside one operation are a defect.
- Use-case Design Notes state the write order, the lock order and the commit point, and that the clock is read once. Reviewers check the implementation against that order.

## Modules

- A module is named with a plural business noun in `snake_case`: `events`, `participations`. An entity is named in the singular.
- Modules never import each other. They meet only in `app/common/contracts` and `app/common/events`.
- A module calls another module only through a port in `app/common/contracts` (AD-3). It imports the Protocol and the value types from there, never from `app.modules.<other>`, and receives the implementation from `app/core/dependencies.py`. The owner module implements the port.
- `geo` (epic 7) has no tables, events or jobs: it serves address search and reverse geocoding through the `GeocodingProvider` port (`app/common/integrations`) with a Redis cache in `infrastructure/redis`; its city bias comes from `CatalogReader`. Both routes share one per-user rolling-minute limit (`geo_rate_limit` in `api/dependencies.py`, counter key an HMAC of the user id). `GEOCODING_PROVIDER=maptiler` binds the MapTiler adapter (`infrastructure/integrations/maptiler_geocoding_provider.py`, `httpx`, key in `MAPTILER_API_KEY`); `app/core/integrations/providers.py` selects it.
- `places` (epic 11) owns four tables (`places`, `place_hours_exceptions`, `place_photos`, `place_categories`) with no cross-module foreign key; `city_id`, `district_id`, `category_id` and `media_id` are plain uuid references. It provides `PlaceCatalogReader` (`app/common/contracts/place_catalog.py`, implemented in `public/`). The `geography` columns use `geoalchemy2`; `postgis` and `pg_trgm` are ensured by the revision.

## Tests

```text
tests/
  <module>/
    api/  application/  domain/  infrastructure/  public/
    integration/
  common/        # tests of app/core and app/common
  unit/          # tests of tool/ scripts and repository policies
  conftest.py
```

Shared test helpers sit directly under `tests/`. Helpers shared by the tests of one module sit directly under `tests/<module>/`.

Every folder from `tests/` down to a test file has an `__init__.py`, so pytest imports a test file by its full dotted name and two modules may each hold a file such as `test_schemas.py`. `make rules-check` fails on a missing one.
