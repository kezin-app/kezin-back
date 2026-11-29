import logging
from collections.abc import AsyncGenerator, Callable, Iterable
from typing import Annotated, Any
from uuid import UUID

import anyio
from fastapi import Depends, Header, Request, Response
from fastapi.dependencies.models import Dependant
from fastapi.encoders import jsonable_encoder
from fastapi.routing import APIRoute, iter_route_contexts
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.entities import CurrentPrincipal
from app.common.idempotency.completion import ClaimedIdempotencyCompletion, IdempotencyUsageError
from app.common.idempotency.entities import (
    IdempotencyClaim,
    IdempotencyIdentity,
    StoredResponse,
)
from app.common.idempotency.exceptions import IdempotentReplay
from app.common.idempotency.hashing import compute_request_hash
from app.common.idempotency.responses import stored_http_response
from app.common.idempotency.store import IdempotencyStore
from app.core.database import SqlAlchemyUnitOfWork
from app.core.logging import get_request_id

logger = logging.getLogger(__name__)

IDEMPOTENCY_KEY_HEADER = "Idempotency-Key"
_IDEMPOTENCY_KEY_DESCRIPTION = (
    "Client-generated UUID for a write that may be queued offline and retried. A repeat with "
    "the same key and the same body returns the stored first response."
)
_SCOPE_ATTRIBUTE = "idempotency_scope"

IdempotencyDependency = Callable[..., AsyncGenerator["IdempotentRequest"]]


class IdempotentRequest(ClaimedIdempotencyCompletion):
    """The first request for its key.

    A use case records the response through `record` (the `IdempotencyCompletion` port); a
    route that owns the response uses `complete`, which also renders it.
    """

    async def complete(self, status_code: int, body: Any = None) -> Response:
        """Record the 2xx response in the current transaction and return it as stored."""
        return stored_http_response(await self.record(status_code, jsonable_encoder(body)))


async def _discard_unfinished(store: IdempotencyStore, claim: IdempotencyClaim) -> None:
    with anyio.CancelScope(shield=True):
        try:
            await store.discard_unfinished(claim)
        except Exception:
            logger.error(
                "idempotency_key_cleanup_failed scope=%s request_id=%s",
                claim.identity.scope,
                get_request_id(),
                exc_info=True,
            )


async def _request_body(request: Request, scope: str) -> bytes:
    try:
        return await request.body()
    except RuntimeError as error:
        raise IdempotencyUsageError(
            f"the idempotent operation {scope} must take its input as a JSON body or path "
            "parameters; Form and File parameters are not supported"
        ) from error


def idempotency_dependency(
    scope: str,
    *,
    principal_dependency: Callable[..., Any],
    session_dependency: Callable[..., Any],
) -> IdempotencyDependency:
    """Build the route dependency of one operation; `scope` is its operation id."""
    if not scope:
        raise IdempotencyUsageError("the idempotency scope must be the operation id")

    async def dependency(
        request: Request,
        idempotency_key: Annotated[
            UUID,
            Header(alias=IDEMPOTENCY_KEY_HEADER, description=_IDEMPOTENCY_KEY_DESCRIPTION),
        ],
        principal: Annotated[CurrentPrincipal, Depends(principal_dependency)],
        session: Annotated[AsyncSession, Depends(session_dependency)],
    ) -> AsyncGenerator[IdempotentRequest]:
        store = IdempotencyStore(session)
        identity = IdempotencyIdentity(
            scope=scope,
            principal_id=principal.user_id,
            key=idempotency_key,
        )
        request_hash = compute_request_hash(
            await _request_body(request, scope),
            request.path_params,
        )
        outcome = await store.begin(identity, request_hash)
        if isinstance(outcome, StoredResponse):
            raise IdempotentReplay(scope, outcome)

        idempotent_request = IdempotentRequest(store, outcome)
        try:
            yield idempotent_request
            if idempotent_request.is_completed and session.in_transaction():
                await SqlAlchemyUnitOfWork(session).commit()
        except BaseException:
            await _discard_unfinished(store, outcome)
            raise
        if not idempotent_request.is_completed:
            logger.error(
                "idempotent_request_not_completed scope=%s method=%s path=%s request_id=%s",
                scope,
                request.method,
                request.url.path,
                get_request_id(),
            )
            await _discard_unfinished(store, outcome)

    setattr(dependency, _SCOPE_ATTRIBUTE, scope)
    return dependency


def _declared_scopes(dependant: Dependant) -> list[str]:
    scopes: list[str] = []
    pending = [dependant]
    while pending:
        current = pending.pop()
        scope = getattr(current.call, _SCOPE_ATTRIBUTE, None)
        if isinstance(scope, str):
            scopes.append(scope)
        pending.extend(current.dependencies)
    return scopes


def validate_idempotency_scopes(routes: Iterable[Any]) -> None:
    """Fail unless every idempotent route uses its own operation id as the scope, once."""
    route_of_scope: dict[str, str] = {}
    # Routers mounted with `include_router` are walked too (FastAPI keeps them lazily included).
    for route in iter_route_contexts(list(routes)):
        if not isinstance(route.original_route, APIRoute):
            continue
        path = str(route.path)
        for scope in _declared_scopes(route.dependant):
            if route.operation_id != scope:
                raise IdempotencyUsageError(
                    f"route {path} declares the idempotency scope {scope!r}, its "
                    f"operation_id is {route.operation_id!r}; they must be equal"
                )
            if scope in route_of_scope:
                raise IdempotencyUsageError(
                    f"the idempotency scope {scope!r} is declared by {route_of_scope[scope]} "
                    f"and by {path}"
                )
            route_of_scope[scope] = path
