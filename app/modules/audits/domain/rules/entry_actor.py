from uuid import UUID

from app.common.contracts.accounts import StaffRole
from app.common.contracts.audit import AuditActor

SYSTEM_ACTOR = AuditActor(
    actor_kind="system", actor_id=None, actor_role=None, session_id=None, is_emergency=False
)


def assert_action_actor(actor: AuditActor) -> None:
    """A staff actor names itself and its role; a system actor names neither and is never an
    emergency session (`audits.md` §2.1)."""
    if actor.actor_kind == "system":
        if actor.actor_id is not None or actor.actor_role is not None or actor.is_emergency:
            raise ValueError("a system actor has no id, no role and no emergency session")
        return
    if actor.actor_id is None or actor.actor_role is None:
        raise ValueError("a staff actor needs an id and a role")


def require_access_actor(actor: AuditActor) -> tuple[UUID, StaffRole]:
    """Only staff look at personal data: an access entry needs a staff id and role."""
    if actor.actor_kind != "staff" or actor.actor_id is None or actor.actor_role is None:
        raise ValueError("an access entry needs a staff actor with an id and a role")
    return actor.actor_id, actor.actor_role
