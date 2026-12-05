"""Invitations in the reports chain: `reports.case.created` marks the invitation `reported`, the
moderation target reader finds it only for its recipient, and the admin reader answers the file
view (BRQ-07 S4 step 4, R10, AC12; BRQ-11 A13; BRQ-13 S9, A24, A25). The case event is emitted
through the platform test helper: the one-tap operation `reports_create_invitation_spam_report`
belongs to reports, which adds the real producer-consumer test."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.common.contracts import reports_events
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.modules.invitations.infrastructure.persistence.sqlalchemy_invitation_repository import (
    SqlAlchemyInvitationCooldownRepository,
    SqlAlchemyInvitationRepository,
)
from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import InvitationModel
from app.modules.invitations.public.invitation_admin_reader import (
    InvitationsInvitationAdminReader,
)
from app.modules.invitations.public.invitation_moderation_target_reader import (
    InvitationsModerationTargetReader,
)
from tests.integration_helpers import run_db_operation
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration


def _invite(sender: UUID, recipient: UUID, *, delivered: bool = True) -> UUID:
    invitation = InvitationModel(
        event_id=uuid4(),
        sender_id=sender,
        recipient_id=recipient,
        delivered=delivered,
        sender_local_date=date(2026, 12, 1),
    )

    async def write(session: Any) -> None:
        session.add(invitation)
        await session.commit()

    run_db_operation(write)
    return invitation.id


def test_the_target_reader_finds_a_delivered_invitation_only_for_its_recipient() -> None:
    sender, recipient = uuid4(), uuid4()
    invitation_id = _invite(sender, recipient)
    hidden_id = _invite(sender, uuid4(), delivered=False)

    async def snapshot(session: Any, target: UUID, viewer: UUID | None) -> Any:
        reader = InvitationsModerationTargetReader(SqlAlchemyInvitationRepository(session))
        return await reader.snapshot("invitation", target, viewer)

    found = run_db_operation(lambda s: snapshot(s, invitation_id, recipient))
    assert found is not None and found.owner_user_id == sender and not found.is_removed
    assert set(found.payload) == {
        "invitation_id",
        "event_id",
        "sender_id",
        "recipient_id",
        "created_at",
    }
    for target, viewer in (
        (invitation_id, sender),
        (invitation_id, uuid4()),
        (invitation_id, None),
        (hidden_id, recipient),
        (uuid4(), recipient),
    ):
        assert run_db_operation(lambda s, t=target, v=viewer: snapshot(s, t, v)) is None  # type: ignore[misc]


def test_a_case_created_event_marks_the_invitation_reported_and_the_file_view_reads_it(
    integration_settings: Any,
) -> None:
    sender, recipient = uuid4(), uuid4()
    invitation_id = _invite(sender, recipient)
    other_id = _invite(sender, uuid4())
    case_id = uuid4()
    now = datetime.now(UTC)
    # A full `reports.case.created` v1 body: every subscriber of the event receives it, and the
    # requests projection reads the case fields the producer always sends.
    payload = {
        "case_id": str(case_id),
        "case_number": "KZ-2026-000001",
        "kind": "report",
        "source": "app",
        "reporter_user_id": str(recipient),
        "target_type": "invitation",
        "target_id": str(invitation_id),
        "target_owner_user_id": str(sender),
        "target_title": None,
        "category": "r11",
        "severity": None,
        "status": "received",
        "created_at": now.isoformat(),
        "due_at": (now + timedelta(days=3)).isoformat(),
        "review_due_at": None,
        "appeal_subject_type": None,
        "appeal_subject_id": None,
    }

    async def deliver() -> None:
        async with OutboxHarness(
            integration_settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            for body in (payload, {**payload, "target_type": "user", "target_id": str(other_id)}):
                await harness.emit(
                    case_id,
                    name=reports_events.CASE_CREATED,
                    version=reports_events.CASE_CREATED_VERSION,
                    payload=body,
                )
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(deliver())

    async def read(session: Any) -> tuple[dict[UUID, tuple[str, UUID | None]], Any, Any]:
        rows = (
            await session.execute(
                select(InvitationModel).where(InvitationModel.id.in_([invitation_id, other_id]))
            )
        ).scalars()
        reader = InvitationsInvitationAdminReader(
            SqlAlchemyInvitationRepository(session), SqlAlchemyInvitationCooldownRepository(session)
        )
        return (
            {row.id: (row.status, row.report_case_id) for row in rows},
            await reader.get_sender_history(sender),
            await reader.get_invitation(invitation_id),
        )

    statuses, history, facts = run_db_operation(read)
    assert statuses == {invitation_id: ("reported", case_id), other_id: ("sent", None)}
    assert (history.sent_total, history.sent_last_30_days, history.reported_last_30_days) == (
        2,
        2,
        1,
    )
    assert history.cooldown_until is None
    assert facts is not None and facts.recipient_id == recipient
