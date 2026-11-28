# Integration Testing

- Integration tests must use only synthetic data created specifically for the test suite.
- Integration tests must never use, copy, import, query, or mutate real development, staging, or
  production data.
- Never use production database dumps, real user identities, email addresses, phone numbers,
  credentials, access tokens, uploaded files, or captured production payloads as test fixtures.
- All required records must be generated through deterministic factories, builders, fixtures, or
  helper functions and must be safe to commit to the repository.
- Real infrastructure components are allowed only when they are isolated test instances or
  disposable local/CI containers. Using a real database engine does not permit using real business
  data.
- Tests must fail safely instead of falling back to a development or production service when an
  isolated test dependency is unavailable.

- Integration tests must validate interaction between multiple real components.
- Integration tests must verify that components work together correctly, not just in isolation.
- Integration tests should primarily target:
  - repositories
  - database queries
  - transactions
  - API endpoints
  - middleware
  - dependency injection wiring
  - auth flows
  - permission boundaries
  - infrastructure integrations

- Classify integration tests by the boundary they verify:
  - repository integration tests
  - API integration tests
  - auth flow integration tests
  - infrastructure integration tests
  - middleware integration tests

- Integration tests should live under module-owned test folders:
  - `tests/<module>/integration/`
  - or `tests/<module>/<layer>/integration/` when layer ownership is clearer.
  - platform integration tests for `app/core` and `app/common` live in `tests/common/` as `*_integration.py`; `tests/unit/` holds tool and policy tests and no integration tests.

- Integration test filenames should include `_integration` when unit and integration tests could be confused.

- Integration tests must use:
  - real database
  - real ORM
  - real schema initialization
  - real dependency graph

- Integration tests must not mock repositories, ORM models, database sessions, use cases under test, or internal services being integrated.

- Integration tests may use:
  - real Redis
  - real cache layer
  - real message broker
  - sandbox external providers

- Integration tests should mock or fake:
  - payment execution
  - email delivery
  - SMS delivery
  - external AI requests
  - third-party production services

- Fake only side effects outside the system boundary. Do not fake internal persistence or internal workflow coordination in integration tests.

- Repository integration tests should verify:
  - filtering
  - pagination
  - sorting
  - joins
  - relation loading
  - transaction rollback
  - uniqueness constraints
  - soft delete behavior

- API integration tests should verify:
  - request validation
  - authentication
  - authorization
  - middleware behavior
  - response structure
  - error responses
  - localization
  - rate limiting
  - serialization and deserialization

- GET collection API integration tests must cover all shared query input fields: `page_number`, `limit`, `sorting_method`, and `sort_key`. Include valid defaults, boundary failures, invalid enum values, empty values, ascending sort, descending sort, invalid sort keys, and any endpoint-specific fields added by extending the base list request.
- Auth integration tests should verify:
  - login flow
  - refresh flow
  - token revocation
  - session persistence
  - refresh token rotation
  - protected endpoint access

- Integration tests must validate transaction behavior for multi-step workflows.
- Integration tests must verify real persistence behavior instead of mocked repository behavior.
- Integration tests must validate interaction between use cases, repositories, services, and infrastructure implementations.
- Integration tests should run in isolated test environments.
- Integration tests should use dedicated test databases.
- Integration tests should reset state between test runs.
- Each integration test must run with isolated database state.
- Integration tests should clean tables before or after each test, or use transaction rollback fixtures.
- Integration tests must not depend on test execution order.
- Integration tests should create required data through factories, builders, fixtures, or helper functions.
- Integration tests must avoid hard-coded shared mutable records.
- Integration tests should be executable in CI/CD pipelines.
- Integration tests should be runnable in GitHub Actions using service containers.
- Integration tests must be runnable through the project Makefile test command.
- CI configuration must use the same integration test command that developers use locally.
- GitHub Actions integration tests should use service containers for databases and other real infrastructure dependencies.
- Integration tests must initialize schema with `alembic upgrade head`, the same migration path the application uses. Never call `Base.metadata.create_all`.
- Locally, integration tests run on the local stack's PostgreSQL and Redis with a dedicated test database and a dedicated Redis database index; they must refuse to run against the development database or the development Redis index.
- Integration tests must fail if the schema cannot be built from an empty state.
- Integration tests should be fewer than unit tests and focused on critical paths.
- Do not duplicate every unit test scenario at integration level.
- Integration tests must prioritize:
  - auth and security flows
  - transaction-heavy workflows
  - database integrity
  - permission boundaries
  - critical API contracts
  - infrastructure reliability

- For this backend, prioritize integration tests in this order:
  - auth login -> verify -> access protected endpoint
  - refresh token rotation
  - revoked token cannot access protected endpoint
  - users permission boundaries
  - repository pagination, filtering, and sorting
  - localization through `Accept-Language`
  - rate limiting on auth endpoints

- Integration tests should not attempt to fully test third-party providers themselves.
- Integration tests should focus on verifying correct integration boundaries and behavior.

## Real-worker tests and repository coverage

- A test that runs the real worker must not assert job-run counts or storage-open counts. The real worker also runs the periodic jobs (the `:00` and `:15` ticks), so such counts fail within ten minutes after a tick. Assert the outcome of the job under test (rows, events, stored objects) instead.
- Every repository method a use case relies on needs at least one test against the real database. A use-case test that passes only through a fake does not cover the SQL (filters, ordering, keyset paging, rollback, upserts).
