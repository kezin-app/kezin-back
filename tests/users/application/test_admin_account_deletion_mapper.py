from datetime import UTC, date, datetime
from uuid import uuid4

from app.modules.users.application.dto import AdminHeldScopeDto
from app.modules.users.application.mappers.admin_data_subject_request_mapper import (
    admin_account_deletion,
)
from app.modules.users.domain.entities import AccountDeletion, HeldScope
from app.modules.users.domain.enums import DeletionReason, DeletionSource, DeletionStatus


def test_an_open_case_that_holds_an_event_and_its_photos_is_listed_once() -> None:
    case_id = uuid4()
    deletion = AccountDeletion(
        id=uuid4(),
        user_id=uuid4(),
        source=DeletionSource.USER,
        reason=DeletionReason.USER_REQUEST,
        requested_at=datetime(2026, 12, 1, tzinfo=UTC),
        verified_at=None,
        sign_in_blocked_at=None,
        due_on=date(2026, 12, 22),
        status=DeletionStatus.PARTIALLY_HELD,
        held_scopes=(
            HeldScope(hold_id=case_id, module="events", object_type="event", object_ids=(uuid4(),)),
            HeldScope(hold_id=case_id, module="media", object_type="media", object_ids=(uuid4(),)),
        ),
    )

    view = admin_account_deletion(deletion, due_soon=False, labels={}, staff={})

    assert view.held_scopes == (
        AdminHeldScopeDto(scope=f"case:{case_id}", reason=None, case_id=case_id),
    )
