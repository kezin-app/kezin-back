from app.common.idempotency.dependency import IdempotencyDependency, idempotency_dependency
from app.core.authentication import get_current_principal, get_restricted_session_principal
from app.core.database import get_db


def idempotent(scope: str, *, allow_restricted_session: bool = False) -> IdempotencyDependency:
    """Idempotency-Key dependency of an offline-retryable write; `scope` is its operation id.

    Declare it as `Annotated[IdempotentRequest, Depends(idempotent("<operation_id>"))]` on a
    route whose `operation_id` is the same string and whose decorator passes
    `responses=IDEMPOTENCY_RESPONSES`.

    The default rejects a restricted session (scope account_restricted). Pass
    `allow_restricted_session=True` only when the contract operation carries
    `x-allow-restricted-session: true`; it is then the route's `RestrictedSessionAllowed` opt-in.
    """
    return idempotency_dependency(
        scope,
        principal_dependency=(
            get_restricted_session_principal if allow_restricted_session else get_current_principal
        ),
        session_dependency=get_db,
    )
