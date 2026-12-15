"""Producer-consumer test of reports and users (reports story 10-6; users story 3-10).

Reports creates the actions through its own operation and the real outbox; the real worker
(dispatcher, `reports.dispatch_moderation_actions` and the users subscribers) carries them. No
event payload is written by hand. Time moves only by rewriting the clocks of a stored action,
as nothing else may edit it.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.jobs import defer_job_now
from app.core.outbox.models import OutboxEventModel
from app.modules.reports.application.jobs import DISPATCH_MODERATION_ACTIONS_JOB_NAME
from app.modules.reports.application.operations.create_moderation_action_operation import (
    CreateActionCommand,
)
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    LiftReason,
    Severity,
    TargetType,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import ModerationActionModel
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAccountHoldModel,
    UserDeletionModel,
    UserModel,
)
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    auth_headers,
    create_authenticated_user,
    seed_active_user,
)
from tests.outbox_harness import OutboxHarness
from tests.reports.integration.reports_support import create_action, seed_case, shift_action

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _harness(settings: Any) -> OutboxHarness:
    return OutboxHarness(
        settings,
        events=build_event_registry(),
        subscribers=build_subscribers(),
        jobs=build_module_jobs(),
    )


async def _run(settings: Any, *, dispatch: bool = False) -> None:
    async with _harness(settings) as harness:
        if dispatch:
            await defer_job_now(
                harness.runtime.job_app, harness.jobs, DISPATCH_MODERATION_ACTIONS_JOB_NAME
            )
        await harness.run_until_idle()
        assert await harness.count("outbox_dead_letters") == 0


async def _user(maker: SessionMaker, user_id: UUID) -> UserModel:
    async with maker() as session:
        return (
            await session.execute(select(UserModel).where(UserModel.id == user_id))
        ).scalar_one()


async def _holds(maker: SessionMaker, user_id: UUID) -> list[UserAccountHoldModel]:
    async with maker() as session:
        rows = await session.execute(
            select(UserAccountHoldModel)
            .where(UserAccountHoldModel.user_id == user_id)
            .order_by(UserAccountHoldModel.created_at)
        )
        return list(rows.scalars())


async def _event_names(maker: SessionMaker, action_id: UUID) -> list[str]:
    async with maker() as session:
        rows = await session.execute(
            select(OutboxEventModel.name)
            .where(OutboxEventModel.aggregate_id == action_id)
            .order_by(OutboxEventModel.aggregate_seq)
        )
        return list(rows.scalars())


async def _suspended_user(
    settings: Any, maker: SessionMaker, **changes: Any
) -> tuple[UUID, UUID, UUID]:
    """An active user, a case and a suspension action, carried to users by the worker."""
    user_id = await seed_active_user(maker)
    reporter_id = await seed_active_user(maker)
    case_id = await asyncio.to_thread(
        seed_case, reporter_user_id=reporter_id, target_owner_user_id=user_id
    )
    values: dict[str, Any] = {
        "action_type": ActionType.SUSPEND,
        "actor_kind": ActorKind.STAFF,
        "actor_staff_id": uuid4(),
        "target_type": TargetType.USER,
        "target_id": user_id,
        "subject_user_id": user_id,
        "case_id": case_id,
        "duration_days": 7,
        "rule_code": "P19",
        "reason": "Events whose purpose is dating.",
        "severity": Severity.S2,
    }
    values.update(changes)
    action_id = await asyncio.to_thread(create_action, CreateActionCommand(**values))
    await _run(settings)
    return user_id, case_id, action_id


def test_a_suspended_user_appeals_the_decision_named_by_the_refusal(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: SessionMaker,
) -> None:
    """The `appeal_case_id` of ACCOUNT_SUSPENDED is the id `POST /v1/appeals` takes."""
    user = create_authenticated_user(integration_client, integration_settings)
    reporter_id = asyncio.run(seed_active_user(integration_session_maker))
    case_id = seed_case(reporter_user_id=reporter_id, target_owner_user_id=user.id)
    action_id = create_action(
        CreateActionCommand(
            action_type=ActionType.SUSPEND,
            actor_kind=ActorKind.STAFF,
            actor_staff_id=uuid4(),
            target_type=TargetType.USER,
            target_id=user.id,
            subject_user_id=user.id,
            case_id=case_id,
            duration_days=7,
            rule_code="P19",
            reason="Events whose purpose is dating.",
            severity=Severity.S2,
        )
    )
    asyncio.run(_run(integration_settings))
    refreshed = integration_client.post(
        "/v1/auth/refresh", json={"refresh_token": user.refresh_token}
    )
    assert refreshed.status_code == 200, refreshed.text
    headers = auth_headers(refreshed.json()["tokens"]["access_token"])

    refusal = assert_error_response(
        integration_client.get("/v1/users/me/profile", headers=headers),
        status=403,
        error_code="ACCOUNT_SUSPENDED",
    )
    appealed = integration_client.post(
        "/v1/appeals",
        json={
            "subject_type": "moderation_decision",
            "subject_id": refusal["details"]["appeal_case_id"],
            "description": None,
            "evidence_media_ids": [],
        },
        headers={**headers, "Idempotency-Key": str(uuid4())},
    )

    assert refusal["details"]["appeal_case_id"] == str(action_id)
    assert appealed.status_code == 201, appealed.text


def test_a_suspension_holds_the_account_and_its_expiry_releases_it(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    async def scenario() -> None:
        user_id, case_id, action_id = await _suspended_user(
            integration_settings, integration_session_maker
        )
        user = await _user(integration_session_maker, user_id)
        assert (user.status, user.status_reason_code, user.status_case_id) == (
            "suspended",
            "p19",
            case_id,
        )
        (hold,) = await _holds(integration_session_maker, user_id)
        assert (hold.kind, hold.source, hold.source_ref) == (
            "suspension",
            "reports_action",
            action_id,
        )

        # Seven days pass: only the stored clocks of the action move.
        past = datetime.now(UTC) - timedelta(minutes=1)
        await asyncio.to_thread(
            shift_action,
            action_id,
            starts_at=past - timedelta(days=7),
            ends_at=past,
            created_at=past - timedelta(days=7),
            applied_emitted_at=past - timedelta(days=7),
        )
        await _run(integration_settings, dispatch=True)
        await _run(integration_settings, dispatch=True)

        assert (await _user(integration_session_maker, user_id)).status == "active"
        (released,) = await _holds(integration_session_maker, user_id)
        assert released.release_cause == "moderation_ended"
        assert await _event_names(integration_session_maker, action_id) == [
            "reports.moderation_action.applied",
            "reports.moderation_action.ended",
        ]

    asyncio.run(scenario())


def test_a_restore_releases_the_hold_with_the_appeal_reason(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    async def scenario() -> None:
        user_id, case_id, action_id = await _suspended_user(
            integration_settings, integration_session_maker
        )
        restore_id = await asyncio.to_thread(
            create_action,
            CreateActionCommand(
                action_type=ActionType.RESTORE,
                actor_kind=ActorKind.STAFF,
                actor_staff_id=uuid4(),
                case_id=case_id,
                reverts_action_id=action_id,
                restore_reason=LiftReason.APPEAL_UPHELD,
            ),
        )
        await _run(integration_settings)

        assert (await _user(integration_session_maker, user_id)).status == "active"
        (hold,) = await _holds(integration_session_maker, user_id)
        assert hold.release_cause == "moderation_reverted"
        assert await _event_names(integration_session_maker, restore_id) == [
            "reports.moderation_action.reverted"
        ]
        # The reverted action is never ended later.
        past = datetime.now(UTC) - timedelta(minutes=1)
        await asyncio.to_thread(
            shift_action, action_id, ends_at=past, starts_at=past - timedelta(days=7)
        )
        await _run(integration_settings, dispatch=True)
        assert await _event_names(integration_session_maker, action_id) == [
            "reports.moderation_action.applied"
        ]

    asyncio.run(scenario())


def test_a_scheduled_ban_applies_after_its_cooling_period(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    async def scenario() -> None:
        user_id, case_id, action_id = await _suspended_user(
            integration_settings,
            integration_session_maker,
            action_type=ActionType.BAN,
            duration_days=None,
        )
        # Not started yet: the account is untouched and no event exists.
        assert (await _user(integration_session_maker, user_id)).status == "active"
        assert await _event_names(integration_session_maker, action_id) == []

        past = datetime.now(UTC) - timedelta(minutes=1)
        await asyncio.to_thread(shift_action, action_id, starts_at=past)
        await _run(integration_settings, dispatch=True)

        assert (await _user(integration_session_maker, user_id)).status == "banned"
        assert await _event_names(integration_session_maker, action_id) == [
            "reports.moderation_action.applied"
        ]
        assert case_id

    asyncio.run(scenario())


def test_a_suspected_minor_who_does_not_refute_in_seven_days_starts_the_under_age_deletion(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    async def scenario() -> None:
        user_id, _case_id, action_id = await _suspended_user(
            integration_settings,
            integration_session_maker,
            duration_days=None,
            is_suspected_minor=True,
            severity=Severity.S1,
            rule_code="R2",
        )
        assert (await _user(integration_session_maker, user_id)).status == "suspended"

        past = datetime.now(UTC) - timedelta(minutes=1)
        await asyncio.to_thread(shift_action, action_id, age_check_due_at=past)
        await _run(integration_settings, dispatch=True)
        await _run(integration_settings, dispatch=True)

        assert (await _user(integration_session_maker, user_id)).status == "deletion_requested"
        async with integration_session_maker() as session:
            deletions = (
                (
                    await session.execute(
                        select(UserDeletionModel).where(UserDeletionModel.user_id == user_id)
                    )
                )
                .scalars()
                .all()
            )
            action = (
                await session.execute(
                    select(ModerationActionModel).where(ModerationActionModel.id == action_id)
                )
            ).scalar_one()
        assert len(deletions) == 1
        assert action.age_check_outcome == "expired" and action.age_check_decided_at is not None
        # Two aggregates share the action id, so only the set of events is fixed.
        assert sorted(await _event_names(integration_session_maker, action_id)) == [
            "reports.age_check.expired",
            "reports.moderation_action.applied",
        ]

    asyncio.run(scenario())
