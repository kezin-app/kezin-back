import asyncio
from typing import cast
from uuid import UUID, uuid4

import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.email import EmailMessage, EmailProvider, EmailReceipt
from app.modules.notifications.application.dto import GuestCaseEmail, NotificationDraft
from app.modules.notifications.application.use_cases.create_report_notice import (
    CreateReportNoticeUseCase,
)
from app.modules.notifications.application.use_cases.notify_case_status import (
    NotifyCaseStatusUseCase,
)
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import (
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)
from tests.notifications.application.use_cases._account_doubles import Accounts, Pipeline


class RecordingEmail:
    def __init__(self, *, fail: bool = False) -> None:
        self.sent: list[EmailMessage] = []
        self._fail = fail

    async def send(self, message: EmailMessage) -> EmailReceipt:
        if self._fail:
            raise DependencyUnavailableError("email")
        self.sent.append(message)
        return EmailReceipt(message_id=f"email-{len(self.sent)}")


def _draft(*recipients: UUID, variant: NotificationVariant) -> NotificationDraft:
    return NotificationDraft(
        recipient_ids=recipients,
        type=NotificationType.CASE_UPDATE,
        variant=variant,
        params={"case_number": "KZ-2026-000123"},
        is_private_event=False,
        target=NotificationTarget(type=NotificationTargetType.REQUEST, request_id=uuid4()),
        source_outbox_id=uuid4(),
    )


def _run(
    pipeline: Pipeline,
    email: RecordingEmail,
    draft: NotificationDraft | None,
    guest: GuestCaseEmail | None,
) -> int:
    use_case = NotifyCaseStatusUseCase(
        *pipeline.creation()[:5], cast(EmailProvider, email), pipeline.creation()[5]
    )
    return asyncio.run(use_case.execute(draft, guest))


def test_a_reply_creates_a_center_item_for_each_recipient_and_no_e_mail() -> None:
    reporter, subject = uuid4(), uuid4()
    pipeline, email = Pipeline(), RecordingEmail()

    sent = _run(
        pipeline, email, _draft(reporter, subject, variant=NotificationVariant.ANSWERED), None
    )

    assert sent == 0 and email.sent == []
    assert sorted(row.user_id for row in pipeline.notifications.rows.values()) == sorted(
        [reporter, subject]
    )
    assert len(pipeline.outbox.jobs) == 2


def test_a_guest_complaint_gets_one_e_mail_with_the_case_number() -> None:
    pipeline, email = Pipeline(), RecordingEmail()
    guest = GuestCaseEmail("guest@example.com", "KZ-2026-000123", NotificationVariant.ANSWERED)

    sent = _run(pipeline, email, None, guest)

    assert sent == 1 and pipeline.notifications.rows == {}
    [message] = email.sent
    assert message.to_address == "guest@example.com"
    assert "KZ-2026-000123" in message.body
    assert message.subject == "Ответ на обращение"


def test_a_provider_outage_raises_so_the_delivery_is_retried() -> None:
    guest = GuestCaseEmail(
        "guest@example.com", "KZ-2026-000123", NotificationVariant.STATUS_CHANGED
    )

    with pytest.raises(DependencyUnavailableError):
        _run(Pipeline(), RecordingEmail(fail=True), None, guest)


def test_nothing_happens_without_a_draft_and_a_guest() -> None:
    pipeline, email = Pipeline(), RecordingEmail()

    assert _run(pipeline, email, None, None) == 0
    assert pipeline.notifications.rows == {} and email.sent == []


def test_an_erased_recipient_gets_nothing() -> None:
    reporter = uuid4()
    pipeline = Pipeline(accounts=Accounts({reporter: "deleted"}, erased=[reporter]))

    _run(pipeline, RecordingEmail(), _draft(reporter, variant=NotificationVariant.RECEIVED), None)

    assert pipeline.notifications.rows == {}


def test_a_redelivery_creates_no_second_row() -> None:
    reporter = uuid4()
    pipeline, draft = Pipeline(), _draft(reporter, variant=NotificationVariant.RECEIVED)

    _run(pipeline, RecordingEmail(), draft, None)
    _run(pipeline, RecordingEmail(), draft, None)

    assert len(pipeline.notifications.rows) == 1


def test_an_n11_reaches_a_suspended_account_but_an_n10_does_not() -> None:
    subject = uuid4()
    pipeline = Pipeline(accounts=Accounts({subject: "suspended"}))
    n11 = NotificationDraft(
        recipient_ids=(subject,),
        type=NotificationType.DECISION_APPLIED,
        variant=NotificationVariant.APPLIED,
        params={"rule_code": "P7"},
        is_private_event=False,
        target=NotificationTarget(type=NotificationTargetType.DECISION, decision_id=uuid4()),
        source_outbox_id=uuid4(),
    )

    created = asyncio.run(CreateReportNoticeUseCase(*pipeline.creation()).execute(n11))
    _run(pipeline, RecordingEmail(), _draft(subject, variant=NotificationVariant.ANSWERED), None)

    assert len(created) == 1
    assert [row.type for row in pipeline.notifications.rows.values()] == [
        NotificationType.DECISION_APPLIED
    ]
