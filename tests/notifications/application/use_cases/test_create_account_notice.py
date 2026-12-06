import asyncio
from uuid import UUID, uuid4

from app.modules.notifications.application.dto import NotificationDraft
from app.modules.notifications.application.use_cases.create_account_notice import (
    CreateAccountNoticeUseCase,
)
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)
from tests.notifications.application.use_cases._account_doubles import Accounts, Pipeline


def _export_ready(user_id: UUID, request_id: UUID) -> NotificationDraft:
    return NotificationDraft(
        recipient_ids=(user_id,),
        type=NotificationType.DATA_EXPORT,
        variant=NotificationVariant.READY,
        params={},
        is_private_event=False,
        target=NotificationTarget(type=NotificationTargetType.REQUEST, request_id=request_id),
        source_outbox_id=uuid4(),
    )


def _run(pipeline: Pipeline, draft: NotificationDraft | None) -> list[UUID]:
    return asyncio.run(CreateAccountNoticeUseCase(*pipeline.creation()).execute(draft))


def test_a_notice_is_created_and_dispatched_at_once() -> None:
    user, request_id = uuid4(), uuid4()
    pipeline = Pipeline()

    [notification_id] = _run(pipeline, _export_ready(user, request_id))

    row = pipeline.notifications.rows[notification_id]
    assert row.target.request_id == request_id
    assert row.delivery_status is DeliveryStatus.PENDING
    assert [job.job_name for job in pipeline.outbox.jobs] == ["notifications.dispatch"]


def test_a_redelivered_event_creates_no_second_row() -> None:
    pipeline, draft = Pipeline(), _export_ready(uuid4(), uuid4())

    _run(pipeline, draft)

    assert _run(pipeline, draft) == []
    assert len(pipeline.notifications.rows) == 1


def test_nothing_for_no_draft_or_an_erased_user() -> None:
    user = uuid4()

    assert _run(Pipeline(), None) == []
    erased = Pipeline(accounts=Accounts({user: "deleted"}, erased=[user]))
    assert _run(erased, _export_ready(user, uuid4())) == []
    assert erased.outbox.jobs == []
