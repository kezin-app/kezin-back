"""Moderation and age-check subscribers with the real worker (users story 3-10 I/O matrix).

The `reports.*` events are emitted through the platform test helper, because reports does not
exist yet; the subscribers and registries are the ones the worker composes.
"""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts import reports_events as reports
from app.common.rate_limit.hashing import IdentifierHasher
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.outbox.delivery import DeliveryOutcome, EventDelivery
from app.core.outbox.models import OutboxEventModel
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import AuthIdentityModel
from app.modules.users.application.subscribers import APPLY_MODERATION_HOLD_SUBSCRIBER
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAccountHoldModel,
    UserDeletionModel,
    UserIdentityFlagModel,
    UserModel,
)
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    auth_headers,
    create_authenticated_user,
    seed_active_user,
)
from tests.outbox_harness import OutboxHarness
from tests.sms_sign_in import SmsSignIn, discard_sms, restore_sms
from tests.users.integration.test_register_user_api_integration import _body, _register

pytestmark = pytest.mark.integration


def _harness(settings: Any) -> OutboxHarness:
    # The jobs are registered without their cron: on start the worker would defer any periodic
    # job whose tick passed less than procrastinate's `max_delay` ago, so the `*/15` erasure job
    # (`users.process_account_deletions`) would erase a `deletion_requested` account mid-test
    # whenever the run starts within 10 minutes after a quarter hour.
    return OutboxHarness(
        settings,
        events=build_event_registry(),
        subscribers=build_subscribers(),
        jobs=[replace(job, cron=None) for job in build_module_jobs()],
    )


def _applied(user_id: UUID, action_type: str = "suspend", **changes: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "action_id": uuid4(),
        "case_id": uuid4(),
        "group_id": None,
        "actor_kind": "staff",
        "action_type": action_type,
        "restriction_kind": None,
        "target_type": "user",
        "target_id": user_id,
        "subject_user_id": user_id,
        "rule_code": "P19",
        "severity": "S2",
        "is_interim": False,
        "is_suspected_minor": False,
        "starts_at": now,
        "ends_at": now + timedelta(days=7) if action_type == "suspend" else None,
        "appeal_until": None,
        "occurred_at": now,
    }
    payload.update(changes)
    return payload


class Db:
    def __init__(self, session_maker: async_sessionmaker[AsyncSession]) -> None:
        self.session_maker = session_maker

    async def user(self, user_id: UUID) -> UserModel:
        async with self.session_maker() as session:
            return (
                await session.execute(select(UserModel).where(UserModel.id == user_id))
            ).scalar_one()

    async def holds(self, user_id: UUID) -> list[UserAccountHoldModel]:
        async with self.session_maker() as session:
            rows = await session.execute(
                select(UserAccountHoldModel)
                .where(UserAccountHoldModel.user_id == user_id)
                .order_by(UserAccountHoldModel.created_at)
            )
            return list(rows.scalars())

    async def events(self, name: str, user_id: UUID) -> list[dict[str, Any]]:
        async with self.session_maker() as session:
            rows = await session.execute(
                select(OutboxEventModel.payload).where(
                    OutboxEventModel.name == name,
                    OutboxEventModel.payload["user_id"].astext == str(user_id),
                )
            )
            return list(rows.scalars())


async def _emit(harness: OutboxHarness, name: str, version: int, payload: dict[str, Any]) -> Any:
    return await harness.emit(
        payload.get("action_id", uuid4()), name=name, version=version, payload=payload
    )


def test_a_suspension_blocks_the_next_request_and_its_end_restores_the_account(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    db = Db(integration_session_maker)
    user = create_authenticated_user(integration_client, integration_settings)
    payload = _applied(user.id)

    async def scenario() -> None:
        async with _harness(integration_settings) as harness:
            await _emit(harness, reports.MODERATION_ACTION_APPLIED, 3, payload)
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0
        row = await db.user(user.id)
        assert (row.status, row.status_reason_code, row.status_case_id) == (
            "suspended",
            "p19",
            payload["case_id"],
        )
        assert row.status_until is not None
        (hold,) = await db.holds(user.id)
        assert (hold.kind, hold.source, hold.source_ref) == (
            "suspension",
            "reports_action",
            payload["action_id"],
        )

    asyncio.run(scenario())

    # The old token carries the previous authorization version: refused at once.
    stale = integration_client.get("/v1/users/me/profile", headers=auth_headers(user.access_token))
    assert_error_response(stale, status=401, error_code="INVALID_TOKEN")
    # The next sign-in is a restricted session that answers with the suspension.
    refreshed = integration_client.post(
        "/v1/auth/refresh", json={"refresh_token": user.refresh_token}
    )
    assert refreshed.status_code == 200, refreshed.text
    response = integration_client.get(
        "/v1/users/me/profile", headers=auth_headers(refreshed.json()["tokens"]["access_token"])
    )
    body = assert_error_response(response, status=403, error_code="ACCOUNT_SUSPENDED")
    assert body["details"]["appeal_case_id"] == str(payload["action_id"])
    assert "blocked_until" in body["details"]


def test_ending_a_suspension_makes_the_account_active_and_releases_only_that_hold(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    db = Db(integration_session_maker)

    async def scenario() -> None:
        uid = await seed_active_user(integration_session_maker)
        payload = _applied(uid)
        async with _harness(integration_settings) as harness:
            await _emit(harness, reports.MODERATION_ACTION_APPLIED, 3, payload)
            await harness.run_until_idle()
            assert (await db.user(uid)).status == "suspended"
            await _emit(
                harness,
                reports.MODERATION_ACTION_ENDED,
                2,
                {
                    "action_id": payload["action_id"],
                    "action_type": "suspend",
                    "target_type": "user",
                    "target_id": uid,
                    "ended_at": datetime.now(UTC),
                },
            )
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0
        assert (await db.user(uid)).status == "active"
        (hold,) = await db.holds(uid)
        assert hold.release_cause == "moderation_ended"

    asyncio.run(scenario())


def test_ban_then_revert_leaves_the_suspension_and_redelivery_adds_no_second_hold(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    db = Db(integration_session_maker)

    async def scenario() -> None:
        uid = await seed_active_user(integration_session_maker)
        suspend, ban = _applied(uid), _applied(uid, "ban")
        async with _harness(integration_settings) as harness:
            first = await _emit(harness, reports.MODERATION_ACTION_APPLIED, 3, suspend)
            await harness.run_until_idle()
            await _emit(harness, reports.MODERATION_ACTION_APPLIED, 3, ban)
            # The same action emitted again, and the same delivery run again.
            await _emit(harness, reports.MODERATION_ACTION_APPLIED, 3, suspend)
            await harness.run_until_idle()
            outcome = await EventDelivery(harness.session_maker, harness.subscribers).deliver(
                subscriber=APPLY_MODERATION_HOLD_SUBSCRIBER,
                outbox_id=first.outbox_id,
                event_name=first.name,
                previous_attempts=0,
            )
            assert outcome is DeliveryOutcome.DUPLICATE
            assert len(await db.holds(uid)) == 2
            assert (await db.user(uid)).status == "banned"

            await _emit(
                harness,
                reports.MODERATION_ACTION_REVERTED,
                2,
                {
                    "action_id": uuid4(),
                    "reverted_action_id": ban["action_id"],
                    "reverted_action_type": "ban",
                    "target_type": "user",
                    "target_id": uid,
                    "lift_reason": "appeal_upheld",
                    "occurred_at": datetime.now(UTC),
                },
            )
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0
        assert (await db.user(uid)).status == "suspended"
        assert sorted((h.kind, h.release_cause) for h in await db.holds(uid)) == [
            ("ban", "moderation_reverted"),
            ("suspension", None),
        ]
        changes = await db.events("users.user.status_changed", uid)
        assert sorted(c["status"] for c in changes) == ["banned", "suspended", "suspended"]

    asyncio.run(scenario())


def test_a_warning_a_restriction_and_a_non_account_target_change_nothing(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    db = Db(integration_session_maker)

    async def scenario() -> None:
        uid = await seed_active_user(integration_session_maker)
        async with _harness(integration_settings) as harness:
            await _emit(harness, reports.MODERATION_ACTION_APPLIED, 3, _applied(uid, "warn"))
            await _emit(harness, reports.MODERATION_ACTION_APPLIED, 3, _applied(uid, "restrict"))
            await _emit(
                harness,
                reports.MODERATION_ACTION_APPLIED,
                3,
                _applied(uid, "suspend", target_type="event", target_id=uuid4()),
            )
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0
        assert await db.holds(uid) == []
        assert await db.events("users.user.status_changed", uid) == []

    asyncio.run(scenario())


def test_an_event_for_an_erased_user_is_dropped(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    db = Db(integration_session_maker)

    async def scenario() -> None:
        uid = await seed_active_user(integration_session_maker)
        async with integration_session_maker() as session:
            row = (await session.execute(select(UserModel).where(UserModel.id == uid))).scalar_one()
            row.status = "deleted"
            row.deleted_at = datetime.now(UTC)
            await session.commit()
        async with _harness(integration_settings) as harness:
            await _emit(harness, reports.MODERATION_ACTION_APPLIED, 3, _applied(uid, "ban"))
            await _emit(
                harness,
                reports.AGE_CHECK_EXPIRED,
                1,
                {"action_id": uuid4(), "user_id": uid, "expired_at": datetime.now(UTC)},
            )
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0
        assert await db.holds(uid) == []
        assert (await db.user(uid)).status == "deleted"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("event", "time_key"),
    [(reports.AGE_CHECK_EXPIRED, "expired_at"), (reports.AGE_CHECK_CONFIRMED, "confirmed_at")],
)
def test_an_age_check_deletes_the_account_and_revokes_its_sessions(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
    event: str,
    time_key: str,
) -> None:
    db = Db(integration_session_maker)
    user = create_authenticated_user(integration_client, integration_settings)

    async def scenario() -> None:
        async with _harness(integration_settings) as harness:
            payload = {"action_id": uuid4(), "user_id": user.id, time_key: datetime.now(UTC)}
            await _emit(harness, event, 1, payload)
            await harness.run_until_idle()
            # A second event for the account already leaving changes nothing.
            await _emit(harness, event, 1, {**payload, "action_id": uuid4()})
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0
        assert (await db.user(user.id)).status == "deletion_requested"
        (hold,) = await db.holds(user.id)
        async with integration_session_maker() as session:
            (deletion,) = (
                await session.execute(
                    select(UserDeletionModel).where(UserDeletionModel.user_id == user.id)
                )
            ).scalars()
        assert (deletion.source, deletion.reason, deletion.status) == (
            "staff",
            "under_age",
            "sign_in_blocked",
        )
        assert (hold.kind, hold.source, hold.source_ref) == ("age_check", "age_check", deletion.id)
        (requested,) = await db.events("users.user.deletion_requested", user.id)
        assert requested["reason"] == "under_age"

    asyncio.run(scenario())

    refresh = integration_client.post(
        "/v1/auth/refresh", json={"refresh_token": user.refresh_token}
    )
    assert_error_response(refresh, status=401, error_code="SESSION_REVOKED")


def test_a_suspected_minor_suspension_flags_the_phone_and_blocks_registration(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    db = Db(integration_session_maker)
    discard_sms(integration_client.app)
    try:
        sign_in = SmsSignIn(integration_client, integration_settings)
        registered = _register(integration_client, _body(sign_in.registration_token()))
        assert registered.status_code == 201, registered.text
        user_id = UUID(registered.json()["user_id"])
        phone_hash = IdentifierHasher(integration_settings.auth_identifier_hmac_key).digest(
            sign_in.phone
        )

        async def scenario() -> None:
            async with _harness(integration_settings) as harness:
                await _emit(
                    harness,
                    reports.MODERATION_ACTION_APPLIED,
                    3,
                    _applied(user_id, is_suspected_minor=True),
                )
                await harness.run_until_idle()
                assert await harness.count("outbox_dead_letters") == 0
            assert (await db.user(user_id)).status == "suspended"
            async with integration_session_maker() as session:
                flags = (
                    (
                        await session.execute(
                            select(UserIdentityFlagModel).where(
                                UserIdentityFlagModel.user_id == user_id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                assert [(f.reason, f.first_date_of_birth) for f in flags] == [
                    ("suspected_minor", None)
                ]
                assert phone_hash in {f.identity_hash for f in flags}
                assert all(f.flagged_until > datetime.now(UTC) + timedelta(days=29) for f in flags)
                # The account is gone from the phone (as after an erasure): registering again
                # with it is refused while the flag lasts.
                await session.execute(
                    delete(AuthIdentityModel).where(AuthIdentityModel.user_id == user_id)
                )
                await session.commit()

        asyncio.run(scenario())

        again = _register(integration_client, _body(sign_in.registration_token()))
        assert_error_response(again, status=403, error_code="REGISTRATION_BLOCKED")
    finally:
        restore_sms(integration_client.app)
