# Performance and reliability

## Performance

- Minimize blocking I/O. Database and external API work should be async when used from async request paths.
- Avoid N+1 database queries. Use explicit eager loading, joins, or batched queries for related data.
- Use the shared pagination contract for list endpoints that can grow; reuse `app/common/pagination` instead of creating new pagination models.
- Make transaction boundaries clear in use cases. Commit on successful workflow completion and rollback on workflow failure.
- Use row locks, advisory locks, unique constraints, or idempotent writes for flows that can race.
- Add caching only when the data access pattern and invalidation behavior are clear.
- Prefer lifespan context managers for application startup and shutdown work instead of `@app.on_event`.

## Failures

- An infrastructure failure is never read as a cache miss, a missing entity, valid credentials, a successful write, an empty result or a default business value.
- A cache miss is an explicit state and may use a documented read-through path to the authoritative source. A connection error, a timeout, malformed cached data and a serialization error are failures, not cache misses.
- Security-sensitive dependencies fail closed. If authorization state cannot be verified, deny the operation or return an explicit dependency-unavailable error. Never continue with guessed or stale permissions.
- Never swallow an unexpected exception. Translate a known infrastructure failure into a stable application error, roll back the state-changing workflow, log safe diagnostic context, and let the global error boundary return the unified error contract.
- Every externally reachable failure path goes through the shared exception boundary and uses the same public response structure, without exposing secrets or internal exception text.
- A state-changing workflow that spans PostgreSQL and Redis defines its ordering, rollback, retry and partial-failure behavior explicitly. Security consistency takes priority over availability.

## Completeness

- New reusable behavior needs focused unit coverage. Critical wiring and security behavior need integration coverage.
- A change is not complete until the formatter, lint, type checks, rule checks, focused tests and diff checks pass.
