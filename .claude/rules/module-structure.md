# Backend module structure and file naming

Applies to everything under `app/modules/`. Every module uses the same folders, the same file names and the same words.

## Check

`make structure-check` runs `tool/ci/module_structure.py`, and the `Project Rules` job runs it on every pull request and merge. It checks the layout, the file names, the required class and function names, and the import rules below.

`make rules-check` runs `tool/ci/code_rules.py` in the same job. It checks the rules of the other files in this folder that can be verified from the source code.

## Module layout

```text
app/modules/<module>/
  api/                              # HTTP only
    router.py                       # endpoints; each calls one use case
    admin_<resource>_router.py      # optional, one per admin resource (staff endpoints)
    schemas.py                      # request and response models
    dependencies.py                 # builds use cases for Depends()
    errors.py                       # ERROR_STATUS: error code -> HTTP status

  application/                      # what the module does
    use_cases/                      # one use case per file
      <verb>_<noun>.py
    operations/                     # one function reused by use cases
      <verb>_<noun>_operation.py
    mappers/                        # pure conversion, no I/O
      <target>_mapper.py
    texts/                          # SMS, push and email texts
      <channel>_<purpose>_text.py
    dto.py                          # use case input and output
    jobs.py                         # background job factories
    subscribers.py                  # event subscriber factories
    # jobs/ and subscribers/ may be packages of <topic>.py files instead of one file when a
    # module has many reactions (notifications): __init__.py aggregates, one file per topic

  domain/                           # pure Python, no framework imports
    entities.py
    enums.py
    exceptions.py
    events.py                       # domain event builders
    rules/                          # pure business rules
      <topic>.py
    interfaces/                     # Protocols this module needs
      repositories.py               #   database access
      stores.py                     #   Redis / key-value state
      integrations.py               #   signing, hashing, storage, providers

  infrastructure/                   # implementations of domain/interfaces
    persistence/
      sqlalchemy_models.py
      sqlalchemy_repositories.py        #   or one sqlalchemy_<aggregate>_repository.py per aggregate
    redis/
      redis_<name>_store.py
    integrations/
      <tech>_<name>.py

  public/                           # what other modules call
    <capability>_reader.py          #   implementation of a read port
    <capability>_service.py         #   implementation of a writing port
```

- Create only the folders the module has content for.
- Never add a folder or a fixed file that is not in this layout.
- No file sits directly under `app/modules/<module>/` except `__init__.py`.

## One word, one meaning

| Word | The only thing it means | Lives in |
|---|---|---|
| use case | An action the API or a job starts. | `application/use_cases/` |
| operation | A function reused by use cases. It may do I/O. | `application/operations/` |
| mapper | Converts one data shape to another. No I/O. | `application/mappers/` |
| text | A message string for SMS, push or email. | `application/texts/` |
| rule | A pure business decision made from data. | `domain/rules/` |
| interface | A Protocol the module needs. | `domain/interfaces/` |
| repository | Database access. | `infrastructure/persistence/` |
| store | Redis or key-value state. | `infrastructure/redis/` |
| integration | Technical code: signing, hashing, file storage, external providers. | `infrastructure/integrations/` |
| port | A Protocol one module offers to the others. | `app/common/contracts/` |
| reader | A read port and its implementation. | `app/common/contracts/`, `public/` |
| service | A writing port and its implementation. Nothing else is a service. | `app/common/contracts/`, `public/` |

## Where a piece of code goes

1. It reads or writes HTTP: `api/`.
2. A router, a job or a subscriber calls it directly: `application/use_cases/`. The job is declared in `application/jobs.py`, the subscriber in `application/subscribers.py`.
3. Two or more use cases call it, and it does I/O: `application/operations/`.
4. It only converts data: `application/mappers/`.
5. It decides something from data alone: `domain/rules/`.
6. It is a Protocol: `domain/interfaces/`.
7. It talks to PostgreSQL, Redis, a library or an SDK: `infrastructure/`.
8. Another module calls it through a port: `public/`.

Code used by only one use case stays in that use case's file.

## File naming rules

### General

1. File and folder names are lowercase `snake_case`, with full words and no abbreviations: `repository`, not `repo`.
2. Folders are plural when they hold many files of one kind (`use_cases/`, `operations/`, `mappers/`, `texts/`, `rules/`, `interfaces/`, `integrations/`). Layer folders keep their fixed names.
3. A fixed file that holds many items is plural (`entities.py`, `enums.py`, `exceptions.py`, `events.py`, `schemas.py`, `repositories.py`, `stores.py`). A file that holds one item is singular and ends with its role (`redis_otp_store.py`, `account_mapper.py`).
4. The file name is the main class or function in `snake_case`: `RedisOtpStore` lives in `redis_otp_store.py`, `revoke_account_sessions` lives in `revoke_account_sessions_operation.py`.
5. The module name is not repeated in file names: `public/session_service.py`, not `public/auth_session_service.py`.
6. A file name never carries a state or a version: no `new_`, `old_`, `tmp_`, `_v2`, `_final`, `_copy`.
7. A private file (used only inside its folder) starts with `_`. Avoid it when the code fits one of the roles above.
8. These names are never used inside a module: `ports`, `shared`, `common`, `utils`, `helpers`, `misc`, `base`, `manager`, `handler`.

### By role

| Role | File name | Class or function name | Example |
|---|---|---|---|
| Use case | `<verb>_<noun>.py` | `<Verb><Noun>UseCase` | `revoke_session.py`, `RevokeSessionUseCase` |
| Operation | `<verb>_<noun>_operation.py` | function `<verb>_<noun>` | `revoke_account_sessions_operation.py`, `revoke_account_sessions` |
| Mapper | `<target>_mapper.py` | functions that return `<Target>` | `access_claims_mapper.py`, `parse_access_token_claims` |
| Text | `<channel>_<purpose>_text.py` | function `<channel>_<purpose>_text` | `sms_otp_text.py`, `sms_otp_text` |
| Rule | `<topic>.py` | pure functions and constants | `otp.py` |
| Repository interface | `repositories.py` | `<Name>Repository` | `AuthRepository` |
| Store interface | `stores.py` | `<Name>Store` | `OtpStore` |
| Integration interface | `integrations.py` | `<Name><Signer / Generator / Hasher / Verifier / Provider / Client / Storage>` | `AccessTokenSigner`, `OtpCodeHasher` |
| ORM models | `sqlalchemy_models.py` | `<Name>Model` | `AuthSessionModel` |
| Repository implementation | `sqlalchemy_repositories.py`; one `sqlalchemy_<aggregate>_repository.py` per aggregate once the single file grows past about 600 lines | `SqlAlchemy<Name>Repository` | `SqlAlchemyAuthRepository`; `sqlalchemy_consent_repository.py`, `SqlAlchemyConsentRepository` |
| Store implementation | `redis_<name>_store.py` | `Redis<Name>Store` | `redis_otp_store.py`, `RedisOtpStore` |
| Integration implementation | `<tech>_<name>.py` | `<Tech><Name>` | `jwt_access_token_signer.py`, `JwtAccessTokenSigner` |
| Read port implementation | `<capability>_reader.py` | `<Module><Capability>Reader` | `active_user_count_reader.py`, `AuthActiveUserCountReader` |
| Writing port implementation | `<capability>_service.py` | `<Module><Capability>Service` | `session_service.py`, `AuthSessionService` |

### Rules that keep names unique

1. An interface and its implementation never share a file name. The interface has the plain name; the implementation starts with its technology: `stores.py` and `redis_otp_store.py`, `repositories.py` and `sqlalchemy_repositories.py` (or `sqlalchemy_<aggregate>_repository.py`).
2. `Service` is used only for writing ports. An integration is named by what it does and never ends in `Service`.
3. A use case file is the plain action. An operation file always ends in `_operation.py`.
4. One public class or function per file in `use_cases/`, `operations/`, `redis/`, `integrations/` and `public/`.
5. A verb comes first in use case and operation names, in the imperative: `request_sms_code`, `revoke_session`, `list_sessions`. Use `get` for one item, `list` for many, `create`, `update`, `remove`.

### Tests

- Tests mirror the module: `tests/<module>/{api,application,domain,infrastructure,public}/`.
- A test file is `test_<source file name>.py`: `test_revoke_session.py`, `test_redis_otp_store.py`.
- An integration test ends in `_integration.py` and lives in `tests/<module>/integration/`: `test_session_service_integration.py`.

## Import rules

1. Imports point inward: `api -> application -> domain`, and `infrastructure -> domain`. `domain` imports none of the other layers and no FastAPI, SQLAlchemy, Pydantic or Redis.
2. `application` imports no `api`, `infrastructure` or `public`, and no FastAPI or Starlette.
3. `public` may import `application` and `domain`. A reader may also import `infrastructure/persistence` to query its own tables. A writing service reaches tables only through the domain repository interface.
4. Modules never import each other. They meet only in `app/common/contracts` and `app/common/events`.
5. A router calls exactly one use case and holds no logic.
6. Only use cases import `application/operations/`.
