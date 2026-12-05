import asyncio
from uuid import uuid4

import pytest

from app.common.authorization.enums import StaffRole
from app.modules.notifications.application.texts.notification_message_text import (
    NotificationTextError,
)
from app.modules.notifications.application.use_cases.mark_staff_alert_read import (
    MarkStaffAlertReadUseCase,
)
from app.modules.notifications.domain.enums import StaffAlertType
from app.modules.notifications.domain.exceptions import StaffAlertNotFoundError
from tests.notifications.application.use_cases._staff_inbox_doubles import (
    DB_SESSION,
    NOW,
    AuditSpy,
    Inbox,
    UnitOfWork,
    audit_context,
    inbox_item,
    staff,
)


def _use_case(inbox: Inbox, spy: AuditSpy, unit_of_work: UnitOfWork) -> MarkStaffAlertReadUseCase:
    return MarkStaffAlertReadUseCase(
        inbox,  # type: ignore[arg-type]
        audit_context(spy),
        DB_SESSION,
        unit_of_work,
        clock=lambda: NOW,
    )


def test_the_first_read_writes_the_read_row_and_the_audit_entry_then_commits() -> None:
    item = inbox_item(StaffAlertType.STAFF_ACCOUNT_LOCKED, params={"locked_until": NOW.isoformat()})
    inbox, spy, unit_of_work = Inbox([item]), AuditSpy(), UnitOfWork()
    principal = staff(StaffRole.ADMIN)

    dto = asyncio.run(_use_case(inbox, spy, unit_of_work).execute(principal, item.id, "en"))

    assert dto.item.read_at == NOW
    assert dto.text.title == "Staff account locked"
    assert unit_of_work.commits == 1
    [entry] = spy.actions
    assert spy.sessions == [DB_SESSION]
    assert entry.action == "notifications.staff_alert.mark_read"
    assert entry.module == "notifications"
    assert (entry.object_type, entry.object_id) == ("staff_alert", item.id)
    assert entry.details == {"alert_type": "staff_account_locked"}
    assert entry.actor.actor_id == principal.user_id
    assert entry.actor.actor_role == "admin"


def test_a_second_read_keeps_the_first_read_at_and_writes_nothing() -> None:
    earlier = NOW.replace(hour=8)
    item = inbox_item(read_at=earlier)
    inbox, spy, unit_of_work = Inbox([item]), AuditSpy(), UnitOfWork()

    dto = asyncio.run(_use_case(inbox, spy, unit_of_work).execute(staff(), item.id, "en"))

    assert dto.item.read_at == earlier
    assert spy.actions == []
    assert unit_of_work.commits == 0
    assert not [call for call in inbox.calls if call[0] == "mark_read"]


def test_a_concurrent_first_read_that_lost_the_race_records_no_audit_entry() -> None:
    item = inbox_item()
    inbox, spy, unit_of_work = Inbox([item], lose_race=True), AuditSpy(), UnitOfWork()

    dto = asyncio.run(_use_case(inbox, spy, unit_of_work).execute(staff(), item.id, "en"))

    assert dto.item.read_at is not None and dto.item.read_at < NOW
    assert spy.actions == []


def test_an_alert_not_addressed_to_the_caller_is_not_found_and_rolled_back() -> None:
    inbox, spy, unit_of_work = Inbox([inbox_item()]), AuditSpy(), UnitOfWork()

    with pytest.raises(StaffAlertNotFoundError) as raised:
        asyncio.run(_use_case(inbox, spy, unit_of_work).execute(staff(), uuid4(), "en"))

    assert raised.value.code == "ADMIN_STAFF_ALERT_NOT_FOUND"
    assert unit_of_work.rollbacks == 1
    assert unit_of_work.commits == 0
    assert spy.actions == []


def test_an_alert_that_cannot_be_rendered_fails_before_anything_is_written() -> None:
    item = inbox_item(StaffAlertType.CASE_OVERDUE, params={})
    inbox, spy, unit_of_work = Inbox([item]), AuditSpy(), UnitOfWork()

    with pytest.raises(NotificationTextError):
        asyncio.run(_use_case(inbox, spy, unit_of_work).execute(staff(), item.id, "en"))

    assert not [call for call in inbox.calls if call[0] == "mark_read"]
    assert spy.actions == []
    assert unit_of_work.commits == 0
    assert unit_of_work.rollbacks == 1
