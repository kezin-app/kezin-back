# Unit Testing

- Unit tests must use only synthetic test data created in the test suite.
- Unit tests must never use, copy, import, or depend on real development, staging, or production
  data.
- Never use real user identities, email addresses, phone numbers, credentials, access tokens,
  uploaded files, database dumps, or captured production payloads in unit tests.
- Replace external dependencies and side effects with mocks, fakes, stubs, factories, or
  deterministic fixtures.
- Test fixtures must contain obviously fictional values and must be safe to commit to the
  repository.

- Unit tests should mainly target:
  - use cases
  - domain business rules
  - auth and security logic
  - permission logic
  - token logic
  - rate limit logic
  - state transition logic
  - complex transformation or mapping logic

- Use case tests should cover:
  - invalid state transitions
  - permission violations
  - duplicate entity scenarios
  - token rotation and reuse
  - rollback scenarios
  - multi-step workflow behavior

- Domain tests should cover:
  - invariants
  - role restrictions
  - entity state rules
  - business constraints

- Security tests should cover:
  - refresh token reuse prevention
  - role escalation prevention
  - invalid or revoked token handling
  - access boundary checks
  - rate limit edge cases

- Service tests should mainly target:
  - token generation and verification
  - password verification
  - retry logic
  - cache logic
  - payload transformation
  - provider response normalization

- Mapper tests are needed only when mapping contains:
  - nested transformations
  - enum conversion
  - fallback logic
  - partial payload handling
  - external API normalization

- Shared request/query input components must have unit tests for default values, boundary validation, enum values, offset/meta helpers, extension through subclassed request models, and invalid input errors.
- Shared pagination and sorting helpers must test both accepted and rejected sort keys, and both ascending and descending ordering behavior when the helper owns that branching.
- Repositories are usually better covered with integration tests instead of unit tests.
- Thin routers, DTOs, simple schemas, constants, enums, and plain ORM models usually do not need unit tests.
- Prioritize unit tests in this order:
  - auth and security
  - business rules
  - workflow orchestration
  - state-changing logic
  - complex transformations

- Test IDs must be the same on every collection: full runs spread over pytest-xdist workers, and xdist refuses to run when two workers collect different tests. A `parametrize` value built at import time from `uuid4()`, `os.urandom`, `secrets` or the clock gets an explicit `pytest.param(..., id="...")`.
