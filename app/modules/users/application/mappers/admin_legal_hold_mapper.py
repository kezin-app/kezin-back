"""The staff view of a legal hold (users.admin.yaml `AdminLegalHoldResponse`)."""

from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.exceptions.base import InvalidDependencyStateError
from app.modules.users.application.dto import AdminLegalHoldDto
from app.modules.users.domain.entities import AdminLegalHoldRecord, StaffRef


def staff_ids_of(holds: Sequence[AdminLegalHoldRecord]) -> set[UUID]:
    """The staff members a list of holds names (who placed and who released them)."""
    return {hold.placed_by for hold in holds} | {
        hold.released_by for hold in holds if hold.released_by is not None
    }


def admin_legal_hold(
    hold: AdminLegalHoldRecord, staff: Mapping[UUID, StaffRef]
) -> AdminLegalHoldDto:
    """A staff member who is no longer a known users row is a dependency state error, not a
    hold without a name."""
    return AdminLegalHoldDto(
        hold_id=hold.id,
        user_id=hold.user_id,
        reason=hold.reason,
        case_id=hold.case_id,
        placed_by=_staff(staff, hold.placed_by),
        placed_at=hold.placed_at,
        released_at=hold.released_at,
        released_by=None if hold.released_by is None else _staff(staff, hold.released_by),
    )


def _staff(staff: Mapping[UUID, StaffRef], user_id: UUID) -> StaffRef:
    found = staff.get(user_id)
    if found is None:
        raise InvalidDependencyStateError("users")
    return found
