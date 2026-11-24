from app.common.idempotency.dependency import IdempotencyDependency, idempotency_dependency
from app.core.authentication import get_current_principal
from app.core.database import get_db


def idempotent(scope: str) -> IdempotencyDependency:
    """Idempotency-Key dependency of an offline-retryable write; `scope` is its operation id.

    Declare it as `Annotated[IdempotentRequest, Depends(idempotent("<operation_id>"))]` on a
    route whose `operation_id` is the same string and whose decorator passes
    `responses=IDEMPOTENCY_RESPONSES`.
    """
    return idempotency_dependency(
        scope,
        principal_dependency=get_current_principal,
        session_dependency=get_db,
    )
