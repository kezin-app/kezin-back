"""The staff view of a data-subject request (users.admin.yaml `AdminDataSubjectRequestResponse`)
and of a deletion job (`AdminAccountDeletion`, DEC-C8)."""

from collections.abc import Mapping
from uuid import UUID

from app.common.exceptions.base import InvalidDependencyStateError
from app.modules.users.application.dto import (
    AdminAccountDeletionDto,
    AdminDataSubjectRequestDto,
    AdminHeldScopeDto,
)
from app.modules.users.domain.entities import (
    AccountDeletion,
    DataSubjectRequest,
    HoldLabel,
    StaffRef,
)
from app.modules.users.domain.enums import DeletionStatus


def admin_data_subject_request(
    request: DataSubjectRequest, staff: Mapping[UUID, StaffRef]
) -> AdminDataSubjectRequestDto:
    """The staff member who registered the request must still be a known users row."""
    creator = staff.get(request.created_by)
    if creator is None:
        raise InvalidDependencyStateError("users")
    return AdminDataSubjectRequestDto(request=request, created_by=creator)


def admin_account_deletion(
    deletion: AccountDeletion,
    *,
    due_soon: bool,
    labels: Mapping[UUID, HoldLabel],
    staff: Mapping[UUID, StaffRef],
) -> AdminAccountDeletionDto:
    """A held scope that names a legal hold shows that hold's scope label, reason and case; one
    that does not (an open matter) shows `case:<id>` and the case, with no reason (DEC-C8). Rows
    that would read the same (one case holding an event and its photos) are listed once."""
    scopes = []
    for held in deletion.held_scopes:
        label = labels.get(held.hold_id)
        if label is None:
            scopes.append(
                AdminHeldScopeDto(scope=f"case:{held.hold_id}", reason=None, case_id=held.hold_id)
            )
        else:
            scopes.append(
                AdminHeldScopeDto(scope=label.scope, reason=label.reason, case_id=label.case_id)
            )
    return AdminAccountDeletionDto(
        deletion=deletion,
        due_soon=due_soon and deletion.status is not DeletionStatus.COMPLETED,
        held_scopes=tuple(dict.fromkeys(scopes)),
        executed_by=None if deletion.actor_id is None else staff.get(deletion.actor_id),
    )
