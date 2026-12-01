"""Idempotency-Key dependency of an admin write (AD-18, BRQ-13 R11).

`app.core.idempotency.idempotent` validates the app user token and refuses a staff token, so an
admin write that needs idempotency declares `staff_idempotent` instead.
"""

from app.common.authorization.enums import StaffRole
from app.common.idempotency.dependency import IdempotencyDependency, idempotency_dependency
from app.core.authentication import require_staff_roles
from app.core.database import get_db


def staff_idempotent(scope: str, *roles: StaffRole) -> IdempotencyDependency:
    """Idempotency-Key dependency of an admin write; `scope` is its operation id.

    The dependency is also the route's role guard: it authenticates the staff token, applies
    `roles` (403 FORBIDDEN for any other role) and keys the stored response by the staff user id,
    so the route declares no second guard. Declare it as
    `Annotated[IdempotentRequest, Depends(staff_idempotent("<operation_id>", StaffRole.ADMIN))]`
    on a route whose `operation_id` is the same string and whose decorator passes
    `responses=IDEMPOTENCY_RESPONSES`. Read the staff principal from the same guard when the
    use case needs it: FastAPI resolves a dependency once per request. The stored response is
    kept for the key's lifetime: an operation whose response carries a one-time secret (a setup
    link) must not be idempotent, or must record a response without the secret.
    """
    return idempotency_dependency(
        scope,
        principal_dependency=require_staff_roles(*roles),
        session_dependency=get_db,
    )
