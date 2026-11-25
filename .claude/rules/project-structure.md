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

## `app/common`: building blocks that modules import

`common` holds only reusable cross-module code. It holds no module-specific business logic.

```text
app/common/
  json_text.py
  contracts/             # ports between modules
  authorization/
    entities.py  enums.py  exceptions.py  repositories.py
    redis_store.py  restricted_session.py  restriction.py
  exceptions/
    base.py  handlers.py  registry.py
  localization/
    service.py  locale_resolver.py
    translations/
      en.json  ru.json  kk.json
  responses/
    error_response.py  success_response.py
  pagination/
    exceptions.py  schemas.py  sqlalchemy.py  utils.py
  idempotency/
    completion.py  dependency.py  entities.py  exceptions.py  hashing.py
    models.py  openapi.py  purge.py  responses.py  store.py
  integrations/          # vendor ports: SMS, push, geocoding
    sms.py  push.py  geocoding.py
  events/
    envelope.py  outbox.py  subscriber.py  jobs.py  json_safe.py  registry.py
```

- Vendor ports live in `app/common/integrations`. Their implementations, including the development and test fakes, live in `app/core/integrations`, until a module owns its own adapter.
- There is no generic permissions package in `app/common`.

## Modules

- A module is named with a plural business noun in `snake_case`: `events`, `participations`. An entity is named in the singular.
- Modules never import each other. They meet only in `app/common/contracts` and `app/common/events`.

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

Shared test helpers sit directly under `tests/`.
