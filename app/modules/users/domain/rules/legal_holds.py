"""Legal holds staff place and release (users.md §2.7; BRQ-13 A11; BRQ-02 A8; DEC-C2).

The request has a reason and an optional case, but the table needs the related data named. With
a case the hold keeps the evidence of that case (module `reports`). Without one there is no
related data to name: the hold is stored against the account, shows in `held_scopes` and keeps
a deletion `partially_held`, but never stops the erasure of the users row.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Final
from uuid import UUID

from app.modules.users.domain.entities import HeldScope

SCOPE_MAX_LENGTH: Final = 100
CASE_HOLD_MODULE: Final = "reports"
CASE_HOLD_OBJECT_TYPE: Final = "case"
ACCOUNT_HOLD_MODULE: Final = "users"
ACCOUNT_HOLD_OBJECT_TYPE: Final = "account"


@dataclass(frozen=True, slots=True)
class HoldTarget:
    scope: str
    held_module: str
    held_object_type: str
    held_object_ids: tuple[UUID, ...]


def hold_target(reason: str, case_id: UUID | None) -> HoldTarget:
    """What a hold keeps, from its request (DEC-C2)."""
    if case_id is not None:
        return HoldTarget(
            scope=f"case:{case_id} evidence"[:SCOPE_MAX_LENGTH],
            held_module=CASE_HOLD_MODULE,
            held_object_type=CASE_HOLD_OBJECT_TYPE,
            held_object_ids=(case_id,),
        )
    return HoldTarget(
        scope=reason[:SCOPE_MAX_LENGTH],
        held_module=ACCOUNT_HOLD_MODULE,
        held_object_type=ACCOUNT_HOLD_OBJECT_TYPE,
        held_object_ids=(),
    )


def split_held_scopes(
    stored: Sequence[HeldScope], still_held_ids: Collection[UUID]
) -> tuple[tuple[HeldScope, ...], tuple[HeldScope, ...]]:
    """`(remaining, released)`: a stored scope remains while its `hold_id` (a legal hold id, or
    the case id of an open matter) is still held, and is released otherwise."""
    remaining = tuple(scope for scope in stored if scope.hold_id in still_held_ids)
    released = tuple(scope for scope in stored if scope.hold_id not in still_held_ids)
    return remaining, released


RELEASE_HELD_SCOPES_JOB_NAME: Final = "users.release_held_scopes"


def release_queueing_lock(hold_id: UUID) -> str:
    """One queued release run per released hold (`<module>.<job>:<entity_id>`)."""
    return f"{RELEASE_HELD_SCOPES_JOB_NAME}:{hold_id}"
