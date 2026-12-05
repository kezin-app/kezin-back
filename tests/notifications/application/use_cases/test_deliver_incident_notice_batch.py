import asyncio
import logging
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.modules.notifications.application.use_cases.deliver_incident_notice_batch import (
    DeliverIncidentNoticeBatchUseCase,
)
from app.modules.notifications.domain.entities import NewNotification, NotificationTarget
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationTargetType,
    NotificationType,
)
from tests.notifications.application.use_cases._staff_doubles import (
    NOW,
    Accounts,
    Identities,
    Notifications,
    Outbox,
    Sms,
)

NOTICE_ID = uuid4()
TEXTS = {"ru": "Текст уведомления", "kk": "Хабарлама мәтіні"}
RU_USER, KK_USER, EN_USER, NO_PHONE, FAILING = (uuid4() for _ in range(5))
PHONES = {
    RU_USER: "+77010000001",
    KK_USER: "+77010000002",
    EN_USER: "+77010000003",
    FAILING: "+77010000005",
}


def _item(user_id: object, source: object = NOTICE_ID) -> NewNotification:
    return NewNotification(
        id=uuid4(),
        user_id=user_id,  # type: ignore[arg-type]
        type=NotificationType.INCIDENT_NOTICE,
        variant=None,
        params={"incident_texts": TEXTS},
        event_id=None,
        event_title=None,
        target=NotificationTarget(type=NotificationTargetType.NONE),
        source_outbox_id=source,  # type: ignore[arg-type]
        merge_key=None,
        merge_window_ends_at=None,
        counts_in_badge=True,
        delivery_status=DeliveryStatus.PENDING,
        held_until=None,
        created_at=datetime(2026, 12, 5, tzinfo=UTC),
        expires_at=datetime(2027, 1, 4, tzinfo=UTC),
    )


def _use_case(
    notifications: Notifications, sms: Sms, outbox: Outbox
) -> DeliverIncidentNoticeBatchUseCase:
    accounts = Accounts(languages={RU_USER: "ru", KK_USER: "kk", EN_USER: "en"})
    return DeliverIncidentNoticeBatchUseCase(
        notifications,  # type: ignore[arg-type]
        accounts,  # type: ignore[arg-type]
        Identities(PHONES),  # type: ignore[arg-type]
        sms,
        outbox,  # type: ignore[arg-type]
        lambda: NOW,
    )


def test_push_requests_one_dispatch_per_stored_item_of_the_notice() -> None:
    notifications, outbox = Notifications(), Outbox()
    mine = [_item(RU_USER), _item(KK_USER)]
    notifications.rows = [*mine, _item(EN_USER), _item(RU_USER, source=uuid4())]

    asyncio.run(
        _use_case(notifications, Sms(), outbox).execute(NOTICE_ID, [RU_USER, KK_USER], ["push"], {})
    )

    assert [job.job_name for job in outbox.jobs] == ["notifications.dispatch"] * 2
    assert sorted(job.args["notification_id"] for job in outbox.jobs) == sorted(
        str(item.id) for item in mine
    )


def test_sms_goes_in_each_language_and_skips_users_without_a_phone(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sms, outbox = Sms(failing={PHONES[FAILING]}), Outbox()

    with caplog.at_level(logging.INFO):
        asyncio.run(
            _use_case(Notifications(), sms, outbox).execute(
                NOTICE_ID, [RU_USER, KK_USER, EN_USER, NO_PHONE, FAILING], ["sms"], TEXTS
            )
        )

    assert [(message.phone_number, message.text) for message in sms.sent] == [
        (PHONES[RU_USER], TEXTS["ru"]),
        (PHONES[KK_USER], TEXTS["kk"]),
        (PHONES[EN_USER], TEXTS["ru"]),
    ]
    assert outbox.jobs == []
    assert "sms_sent=3 sms_no_phone=1 sms_failed=1" in caplog.text
    for secret in [*PHONES.values(), *TEXTS.values(), PHONES[RU_USER][-7:]]:
        assert secret not in caplog.text
