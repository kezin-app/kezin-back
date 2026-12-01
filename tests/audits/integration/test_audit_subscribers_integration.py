"""Audit entries from consumed events (audits story 9.3; BRQ-13 R6, A17, AC13).

The two auth events come from the real staff sign-in (producer-consumer): the entry is written
by the subscribers the worker composes from the events the auth module stored. Reports does not
exist yet, so `reports.moderation_action.applied` is emitted through the platform test helper
with the placeholder declaration; its owner epic adds the real producer-consumer test.
"""

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.common.contracts import reports_events as reports
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.outbox.delivery import DeliveryOutcome, EventDelivery
from app.core.outbox.models import OutboxEventModel
from app.modules.audits.application.subscribers import (
    RECORD_STAFF_SIGN_IN_SUBSCRIBER,
    RECORD_SYSTEM_MODERATION_ACTION_SUBSCRIBER,
)
from app.modules.audits.domain.events import EMERGENCY_ACTION_RECORDED
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.audits.integration.test_audit_service_integration import _assert_valid_chain
from tests.auth.integration.test_staff_sign_in_api_integration import Staff
from tests.integration_helpers import run_db_operation
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

WRONG_PASSWORD = "synthetic-wrong-password-1"


def _harness(settings: Any) -> OutboxHarness:
    return OutboxHarness(
        settings,
        events=build_event_registry(),
        subscribers=build_subscribers(),
        jobs=build_module_jobs(),
    )


def _entries(**filters: Any) -> list[AuditActionEntryModel]:
    async def query(session: Any) -> list[AuditActionEntryModel]:
        statement = select(AuditActionEntryModel).order_by(AuditActionEntryModel.seq)
        for column, value in filters.items():
            statement = statement.where(getattr(AuditActionEntryModel, column) == value)
        return list((await session.scalars(statement)).all())

    return run_db_operation(query)


def _all_entries() -> list[AuditActionEntryModel]:
    return _entries()


def _deliver(settings: Any) -> None:
    async def scenario() -> None:
        async with _harness(settings) as harness:
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())


def _emergency_events(entry_id: UUID) -> int:
    async def count(session: Any) -> int:
        rows = await session.scalars(
            select(OutboxEventModel.outbox_id).where(
                OutboxEventModel.name == EMERGENCY_ACTION_RECORDED,
                OutboxEventModel.aggregate_id == entry_id,
            )
        )
        return len(list(rows))

    return run_db_operation(count)


def test_a_staff_sign_in_becomes_an_action_entry_with_the_role_read_at_consumption(
    integration_client: TestClient, integration_settings: Any
) -> None:
    staff = Staff(role="moderator")
    assert staff.sign_in(integration_client).status_code == 200
    [session] = staff.sessions()

    _deliver(integration_settings)

    [entry] = _entries(actor_id=staff.user_id)
    assert (entry.actor_kind, entry.actor_role, entry.is_emergency) == ("staff", "moderator", False)
    assert (entry.action, entry.module) == ("auth.staff.signed_in", "auth")
    assert (entry.object_type, entry.object_id, entry.session_id) == (
        "staff_session",
        session.id,
        session.id,
    )
    assert set(entry.details) == {"outbox_id", "signed_in_at"}
    assert _emergency_events(entry.id) == 0
    _assert_valid_chain(_all_entries())


def test_an_emergency_sign_in_also_emits_the_emergency_event(
    integration_client: TestClient, integration_settings: Any
) -> None:
    staff = Staff(role="super_admin", is_emergency=True)
    assert staff.sign_in(integration_client).status_code == 200

    _deliver(integration_settings)

    [entry] = _entries(actor_id=staff.user_id)
    assert entry.is_emergency is True and entry.actor_role == "super_admin"
    assert _emergency_events(entry.id) == 1
    _assert_valid_chain(_all_entries())


def test_a_lockout_becomes_an_action_entry_of_the_system(
    integration_client: TestClient, integration_settings: Any
) -> None:
    staff = Staff()
    for _ in range(5):
        staff.sign_in(integration_client, WRONG_PASSWORD)
    stored = staff.credentials()

    _deliver(integration_settings)

    [entry] = _entries(object_id=staff.user_id)
    assert (entry.actor_kind, entry.actor_id, entry.actor_role) == ("system", None, None)
    assert (entry.action, entry.module, entry.object_type) == (
        "auth.staff.locked",
        "auth",
        "staff_account",
    )
    assert datetime.fromisoformat(entry.details["locked_until"]) == stored.locked_until
    _assert_valid_chain(_all_entries())


def test_a_redelivered_sign_in_writes_one_entry(
    integration_client: TestClient, integration_settings: Any
) -> None:
    staff = Staff()
    assert staff.sign_in(integration_client).status_code == 200

    async def scenario() -> None:
        async with _harness(integration_settings) as harness:
            outbox_id = UUID(
                str(
                    await harness.scalar(
                        "SELECT outbox_id FROM outbox_events WHERE name = 'auth.staff.signed_in' "
                        "AND payload->>'user_id' = :user_id",
                        user_id=str(staff.user_id),
                    )
                )
            )
            await harness.run_until(harness.queue_is_idle)
            outcome = await EventDelivery(harness.session_maker, harness.subscribers).deliver(
                subscriber=RECORD_STAFF_SIGN_IN_SUBSCRIBER,
                outbox_id=outbox_id,
                event_name="auth.staff.signed_in",
                previous_attempts=0,
            )
            assert outcome is DeliveryOutcome.DUPLICATE

    asyncio.run(scenario())

    assert len(_entries(actor_id=staff.user_id)) == 1


def test_a_sign_in_of_an_account_that_is_no_longer_staff_is_dead_lettered_without_an_entry(
    integration_client: TestClient, integration_settings: Any
) -> None:
    staff = Staff()
    assert staff.sign_in(integration_client).status_code == 200

    async def demote(session: Any) -> None:
        await session.execute(
            update(UserModel).where(UserModel.id == staff.user_id).values(role="user")
        )
        await session.commit()

    run_db_operation(demote)

    async def scenario() -> None:
        async with _harness(integration_settings) as harness:
            await harness.run_until(harness.queue_is_idle, timeout=60)
            rows = await harness.rows(
                "SELECT subscriber, name FROM outbox_dead_letters WHERE subscriber = :name",
                name=RECORD_STAFF_SIGN_IN_SUBSCRIBER,
            )
            assert [tuple(row) for row in rows] == [
                (RECORD_STAFF_SIGN_IN_SUBSCRIBER, "auth.staff.signed_in")
            ]

    asyncio.run(scenario())

    assert _entries(actor_id=staff.user_id) == []


def _applied(actor_kind: str, **changes: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action_id": uuid4(),
        "case_id": uuid4(),
        "group_id": None,
        "actor_kind": actor_kind,
        "action_type": "hide_content",
        "restriction_kind": None,
        "target_type": "event",
        "target_id": uuid4(),
        "subject_user_id": None,
        "expected_target_state": None,
        "review_round": None,
        "rule_code": "P19",
        "severity": "S2",
        "is_interim": False,
        "is_suspected_minor": False,
        "starts_at": datetime.now(UTC),
        "ends_at": None,
        "appeal_until": None,
        "occurred_at": datetime.now(UTC),
    }
    payload.update(changes)
    return payload


@pytest.mark.usefixtures("integration_session_maker")
def test_only_a_system_moderation_action_becomes_an_entry(integration_settings: Any) -> None:
    system = _applied("system")
    staff = _applied("staff")

    async def scenario() -> None:
        async with _harness(integration_settings) as harness:
            for payload in (staff, system):
                await harness.emit(
                    payload["action_id"],
                    name=reports.MODERATION_ACTION_APPLIED,
                    version=reports.MODERATION_ACTION_APPLIED_VERSION,
                    payload=payload,
                )
            await harness.run_until_idle()
            assert (
                await harness.rows("SELECT subscriber, name, last_error FROM outbox_dead_letters")
                == []
            )

    asyncio.run(scenario())

    assert _entries(object_id=staff["action_id"]) == []
    [entry] = _entries(object_id=system["action_id"], action="reports.moderation_action.applied")
    assert (entry.actor_kind, entry.actor_id, entry.module) == ("system", None, "reports")
    assert (entry.object_type, entry.case_id, entry.rule_code) == (
        "moderation_action",
        system["case_id"],
        "P19",
    )
    assert entry.details["target_id"] == str(system["target_id"])
    assert {entry.details["action_type"], entry.details["severity"]} == {"hide_content", "S2"}
    _assert_valid_chain(_all_entries())


def test_the_subscribers_are_registered_under_their_stable_names() -> None:
    names = {subscriber.name for subscriber in build_subscribers()}

    assert {
        RECORD_STAFF_SIGN_IN_SUBSCRIBER,
        RECORD_SYSTEM_MODERATION_ACTION_SUBSCRIBER,
        "audits.record_staff_lockout",
    } <= names
