import asyncio
from typing import cast
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.incident_notices import IncidentNoticeService
from app.modules.notifications.public.incident_notice_service import (
    NotificationsIncidentNoticeService,
)
from tests.notifications.application.use_cases._staff_doubles import (
    NOW,
    Accounts,
    Notifications,
    Outbox,
)

SESSION = cast(AsyncSession, object())


def test_the_service_returns_the_recipient_count_and_zero_for_an_empty_audience() -> None:
    user_id = uuid4()
    notifications, outbox = Notifications(), Outbox()
    service: IncidentNoticeService = NotificationsIncidentNoticeService(
        notifications_for=lambda _session: notifications,  # type: ignore[arg-type,return-value]
        accounts_for=lambda _session: Accounts(known=[user_id]),  # type: ignore[arg-type,return-value]
        outbox_for=lambda _session: outbox,  # type: ignore[arg-type,return-value]
        clock=lambda: NOW,
    )

    sent = asyncio.run(
        service.send(
            SESSION, uuid4(), "listed_users", [user_id], ["in_app", "push"], {"ru": "Текст"}
        )
    )
    empty = asyncio.run(
        service.send(SESSION, uuid4(), "listed_users", [], ["push"], {"ru": "Текст"})
    )

    assert (sent, empty) == (1, 0)
    assert len(notifications.rows) == 1 and len(outbox.jobs) == 1
