"""Staff alerts and the incident notice on PostgreSQL with the real worker (story 20-12; BRQ-13
A2, A13, A14, A17, S5 step 3, AC3, AC11, AC13; `_ports.md` §StaffAlertService,
§IncidentNoticeService)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.audit import AuditActionInput, AuditActor
from app.common.integrations.email import EmailMessage, EmailReceipt
from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.core.dependencies import (
    build_audit_service,
    build_event_registry,
    build_notification_deps,
    get_incident_notice_service,
    get_staff_alert_service,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import (
    AuthIdentityModel,
    AuthStaffCredentialModel,
)
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.jobs import build_notification_jobs
from app.modules.notifications.application.subscribers import build_notification_subscribers
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationModel,
    NotificationStaffAlertModel,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.integration_helpers import app_profile_fields, seed_active_user
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
DUE = datetime(2026, 12, 9, 12, 0, tzinfo=UTC).isoformat()


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


class RecordingEmail:
    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> EmailReceipt:
        self.sent.append(message)
        return EmailReceipt(message_id=f"email-{len(self.sent)}")


class RecordingSms:
    def __init__(self) -> None:
        self.sent: list[SmsMessage] = []

    async def send(self, message: SmsMessage) -> SmsReceipt:
        self.sent.append(message)
        return SmsReceipt(message_id=f"sms-{len(self.sent)}")


def _deps(email: RecordingEmail | None = None, sms: RecordingSms | None = None) -> NotificationDeps:
    deps = build_notification_deps(build_event_registry())
    return replace(deps, email=email or RecordingEmail(), sms=sms or RecordingSms())


def _harness(settings: Any, deps: NotificationDeps) -> OutboxHarness:
    return OutboxHarness(
        settings,
        events=build_event_registry(),
        subscribers=build_notification_subscribers(deps),
        jobs=build_notification_jobs(deps),
    )


async def seed_staff(
    maker: SessionMaker, role: str, *, emergency: bool = False, disabled: bool = False
) -> tuple[UUID, str]:
    user_id = uuid4()
    email = f"staff-{user_id.hex[:8]}@example.com"
    async with maker() as session:
        session.add(
            UserModel(
                **app_profile_fields(),
                id=user_id,
                role=role,
                status="active",
                authorization_version=1,
                created_at=datetime.now(UTC),
            )
        )
        await session.flush()
        session.add(
            AuthStaffCredentialModel(
                user_id=user_id,
                email=email,
                password_hash="synthetic-hash",
                password_set_at=datetime.now(UTC),
                failed_attempts=0,
                is_emergency=emergency,
                disabled_at=datetime.now(UTC) if disabled else None,
            )
        )
        await session.commit()
    return user_id, email


async def _give_phone(maker: SessionMaker, user_id: UUID, phone: str) -> None:
    async with maker() as session:
        session.add(
            AuthIdentityModel(
                user_id=user_id, provider="phone", subject=phone, verified_at=datetime.now(UTC)
            )
        )
        await session.commit()


async def _alerts(maker: SessionMaker) -> list[NotificationStaffAlertModel]:
    async with maker() as session:
        result = await session.scalars(
            select(NotificationStaffAlertModel).order_by(NotificationStaffAlertModel.created_at)
        )
        return list(result)


async def _job_requests(maker: SessionMaker, name: str) -> int:
    async with maker() as session:
        return int(
            await session.scalar(
                text("SELECT count(*) FROM outbox_events WHERE name = :name"),
                {"name": f"job:{name}"},
            )
            or 0
        )


async def _dead_letters(maker: SessionMaker) -> int:
    async with maker() as session:
        return int(await session.scalar(text("SELECT count(*) FROM outbox_dead_letters")) or 0)


@_async_test
async def test_a_rolled_back_caller_leaves_no_alert_and_no_job_request(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    service = get_staff_alert_service()

    async with maker() as session:
        await service.send(
            session,
            "case_deadline_80",
            ["admin"],
            "case",
            uuid4(),
            {"case_number": "1", "due_at": DUE},
        )
        await session.rollback()

    assert await _alerts(maker) == []
    assert await _job_requests(maker, "notifications.send_staff_alert_email") == 0
    assert await _job_requests(maker, "notifications.send_staff_web_push") == 0


@_async_test
async def test_an_alert_is_stored_once_per_object_and_emailed_by_the_worker(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    maker = integration_session_maker
    _, admin_email = await seed_staff(maker, "admin")
    _, moderator_email = await seed_staff(maker, "moderator")
    await seed_staff(maker, "moderator", disabled=True)
    await seed_staff(maker, "support")
    service = get_staff_alert_service()
    case_id = uuid4()

    for _ in range(2):
        async with maker() as session:
            await service.send(
                session,
                "case_deadline_80",
                ["super_admin", "admin", "moderator"],
                "case",
                case_id,
                {"case_number": "2026-031", "due_at": DUE},
            )
            await session.commit()

    [alert] = await _alerts(maker)
    assert (alert.alert_type, alert.object_type, alert.object_id) == (
        "case_deadline_80",
        "case",
        case_id,
    )
    assert alert.roles == ["super_admin", "admin", "moderator"]
    assert alert.recipient_user_id is None and alert.email_sent_at is None
    assert await _job_requests(maker, "notifications.send_staff_alert_email") == 1
    assert await _job_requests(maker, "notifications.send_staff_web_push") == 1

    email = RecordingEmail()

    async def emailed() -> bool:
        [row] = await _alerts(maker)
        return row.email_sent_at is not None

    async with _harness(integration_settings, _deps(email)) as harness:
        await harness.run_until(emailed)
        await harness.run_until_idle()

    assert sorted(message.to_address for message in email.sent) == sorted(
        [admin_email, moderator_email]
    )
    assert all("2026-031" in message.body for message in email.sent)
    assert await _dead_letters(maker) == 0


@_async_test
async def test_the_incident_notice_creates_items_and_its_batch_pushes_and_texts(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    maker = integration_session_maker
    first = await seed_active_user(maker)
    second = await seed_active_user(maker)
    await _give_phone(maker, first, "+77015550101")
    service = get_incident_notice_service()
    texts = {"ru": "Уведомление об инциденте", "kk": "Оқиға туралы хабарлама"}

    async with maker() as session:
        rolled_back = await service.send(
            session, uuid4(), "listed_users", [first], ["in_app", "push", "sms"], texts
        )
        await session.rollback()
    assert rolled_back == 1
    assert await _job_requests(maker, "notifications.deliver_incident_notice_batch") == 0

    async with maker() as session:
        count = await service.send(
            session, uuid4(), "all_active_users", [], ["in_app", "push", "sms"], texts
        )
        await session.commit()
    assert count == 2

    async with maker() as session:
        items = list(await session.scalars(select(NotificationModel)))
    assert {item.user_id for item in items} == {first, second}
    assert all(
        item.type == "incident_notice" and item.params == {"incident_texts": texts}
        for item in items
    )

    sms = RecordingSms()

    async def settled() -> bool:
        async with maker() as session:
            pending = await session.scalar(
                select(func.count())
                .select_from(NotificationModel)
                .where(NotificationModel.delivery_status == "pending")
            )
        return pending == 0 and len(sms.sent) == 1

    async with _harness(integration_settings, _deps(sms=sms)) as harness:
        await harness.run_until(settled)

    assert [(message.phone_number, message.text) for message in sms.sent] == [
        ("+77015550101", texts["ru"])
    ]
    async with maker() as session:
        statuses = set(await session.scalars(select(NotificationModel.not_delivered_reason)))
    assert statuses == {"no_token"}
    assert await _dead_letters(maker) == 0


@_async_test
async def test_a_registered_incident_alerts_admins_through_the_test_helper(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    maker = integration_session_maker
    _, admin_email = await seed_staff(maker, "admin")
    incident_id = uuid4()
    email = RecordingEmail()

    async def emailed() -> bool:
        rows = await _alerts(maker)
        return len(rows) == 1 and rows[0].email_sent_at is not None

    async with _harness(integration_settings, _deps(email)) as harness:
        await harness.emit(
            incident_id,
            name="incidents.incident.registered",
            payload={
                "incident_id": str(incident_id),
                "incident_number": "INC-2026-004",
                "discovered_at": datetime.now(UTC).isoformat(),
                "authority_due_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
            },
        )
        await harness.run_until(emailed)

    [alert] = await _alerts(maker)
    assert (alert.alert_type, alert.object_type, alert.object_id) == (
        "incident_registered",
        "incident",
        incident_id,
    )
    assert alert.params == {"incident_number": "INC-2026-004"}
    assert [message.to_address for message in email.sent] == [admin_email]


@_async_test
async def test_an_emergency_action_from_the_audit_service_alerts_each_other_super_admin(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    maker = integration_session_maker
    founder_id, founder_email = await seed_staff(maker, "super_admin")
    emergency_id, _ = await seed_staff(maker, "super_admin", emergency=True)
    await seed_staff(maker, "admin")

    async with maker() as session:
        entry_id = await build_audit_service(build_event_registry()).record_action(
            session,
            AuditActionInput(
                actor=AuditActor("staff", emergency_id, "super_admin", uuid4(), True),
                action="users.user.suspend",
                module="users",
                object_type="user",
                object_id=uuid4(),
            ),
        )
        await session.commit()

    email = RecordingEmail()

    async def emailed() -> bool:
        rows = await _alerts(maker)
        return len(rows) == 1 and rows[0].email_sent_at is not None

    async with _harness(integration_settings, _deps(email)) as harness:
        await harness.run_until(emailed)

    [alert] = await _alerts(maker)
    assert alert.alert_type == "emergency_admin_activity"
    assert (alert.recipient_user_id, alert.object_type, alert.object_id) == (
        founder_id,
        "audit_entry",
        entry_id,
    )
    assert [message.to_address for message in email.sent] == [founder_email]
