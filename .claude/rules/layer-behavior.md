# What each layer may do

Where files live and how they are named is in `module-structure.md`. This file says what the code in each place may and may not do.

## API (`api/`)

- Handle HTTP only: parse and validate the request, call one use case, return a declared response schema.
- Keep status codes, headers, OpenAPI metadata, FastAPI dependencies and serialization here.
- Request schemas end in `Request`, response schemas end in `Response`.
- Keep Pydantic schemas inside `api/`. Never pass them into the domain.
- Never touch the database: no SQLAlchemy session, ORM model, ORM query or repository detail in a router.
- Never return an ORM model. Convert the use case result into a response schema.
- No business logic in a router: no workflow ordering, permission decision, token generation, hashing, or call to an integration.

## Use cases (`application/use_cases/`)

- One use case is one complete business scenario. It decides the order of the steps and enforces the rules of that scenario.
- The use case owns the transaction. Several writes in one scenario commit together and roll back together.
- Depend only on interfaces and ports, never on an infrastructure class.
- No FastAPI objects, HTTP details, route schemas or raw SQLAlchemy queries.
- No localized text. Raise a stable error code; the API boundary localizes it.
- Return domain entities, value objects, DTOs from `dto.py`, or an explicit result object.

## Operations, mappers and texts (`application/`)

- An operation follows the same limits as a use case, but it never commits: the calling use case owns the transaction.
- A mapper and a text do no I/O.

## Domain (`domain/`)

- Pure business rules, independent of any framework.
- No HTTP concepts, status codes, schemas, ORM models, localized messages or infrastructure logic.
- A domain exception carries a stable error code, never user-facing text.
- Error codes are `UPPER_SNAKE_CASE`.

## Repositories (`infrastructure/persistence/`)

- Persistence only: read, save, update, delete and query.
- Hide the ORM and the database behind the repository interface.
- Be explicit about filters, ordering, limits, locking and write behavior. No hidden query behavior.
- Never commit, unless the use case explicitly asks for it.
- No business rule that is not about persistence. No tokens, hashing, emails, integrations, localization or workflow coordination.
- Use SQLAlchemy 2 style: `select`, `update`, `delete`, typed `Mapped` models and async sessions.

## Stores and integrations (`infrastructure/redis/`, `infrastructure/integrations/`)

- An integration does one capability: sign a token, hash a password, send a message, store a file, call one provider.
- It never runs a whole workflow and never replaces a use case.
- No HTTP behavior and no response schema construction.

## Infrastructure in general

- Technical implementations only: no business workflow, permission rule or step ordering.
- The interface is defined in `domain/interfaces/` first, then implemented here. Infrastructure is never the source of a contract.
- Never expose an ORM model or an SDK object to the API or the domain.

## Public (`public/`)

- A reader or service implements one port from `app/common/contracts` and returns only the value types of that port.
- A writing service works in the caller's unit of work and never commits.
