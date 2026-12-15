"""The users `AccountReader` and `AccountMergeService` over PostgreSQL (`_ports.md`; AD-10;
BRQ-01 A12, A19, AC8)."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.authorization.redis_store import RedisAccessStateStore, user_version_key
from app.common.contracts.account_merge import AccountMergeNotAllowed
from app.common.contracts.accounts import AccountSummary, NotificationProfile
from app.core.database import SqlAlchemyUnitOfWork
from app.core.dependencies import build_event_registry
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.users.infrastructure.persistence.sqlalchemy_account_hold_repository import (
    SqlAlchemyAccountHoldRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAccountHoldModel,
    UserModel,
)
from app.modules.users.public.account_merge_service import UsersAccountMergeService
from app.modules.users.public.account_reader import UsersAccountReader
from tests.integration_helpers import SEED_CITY_ID, app_profile_fields

pytestmark = pytest.mark.integration


class RevocationRefused:
    """Merge never revokes: auth revokes the provisional sessions itself (`account_linked`)."""

    async def issue_session(self, *args: Any) -> Any:
        raise AssertionError("not used by the merge")

    async def revoke_all_sessions(self, *args: Any) -> int:
        raise AssertionError("the merge revokes nothing")


async def _seed_user(
    session_maker: async_sessionmaker[AsyncSession],
    *,
    role: str = "user",
    status: str = "active",
    **columns: Any,
) -> UUID:
    user_id = uuid4()
    authorization_version = columns.pop("authorization_version", 1)
    async with session_maker() as session:
        session.add(
            UserModel(
                **{**app_profile_fields(), **columns},
                id=user_id,
                role=role,
                status=status,
                authorization_version=authorization_version,
                created_at=datetime.now(UTC),
            )
        )
        await session.commit()
    return user_id


def _hold(
    user_id: UUID,
    kind: str,
    action_id: UUID,
    *,
    created_days_ago: int = 0,
    released: bool = False,
) -> UserAccountHoldModel:
    now = datetime.now(UTC)
    return UserAccountHoldModel(
        hold_id=uuid4(),
        user_id=user_id,
        kind=kind,
        source="reports_action",
        source_ref=action_id,
        case_id=uuid4(),
        starts_at=now - timedelta(days=created_days_ago),
        ends_at=None,
        created_at=now - timedelta(days=created_days_ago),
        released_at=now if released else None,
        release_cause="moderation_ended" if released else None,
    )


def _merge_service(redis: Redis) -> UsersAccountMergeService:
    events = build_event_registry()
    return UsersAccountMergeService(
        holds_for=SqlAlchemyAccountHoldRepository,
        outbox_for=lambda session: OutboxStore(session, events),
        sessions=RevocationRefused(),
        access_state=RedisAccessStateStore(redis, ttl_seconds=60),
    )


async def _with_redis[T](settings: Any, scenario: Any) -> T:
    redis = Redis.from_url(settings.redis_url, decode_responses=False)
    try:
        return await scenario(redis)
    finally:
        await redis.aclose()


async def _merge_facts(
    session_maker: async_sessionmaker[AsyncSession], user_id: UUID
) -> dict[str, Any]:
    async with session_maker() as session:
        user = (
            await session.execute(
                select(UserModel.status, UserModel.authorization_version).where(
                    UserModel.id == user_id
                )
            )
        ).one()
        holds = (
            await session.execute(
                select(UserAccountHoldModel.kind, UserAccountHoldModel.source_ref).where(
                    UserAccountHoldModel.user_id == user_id
                )
            )
        ).all()
        events = (
            await session.execute(
                select(OutboxEventModel.name, OutboxEventModel.payload)
                .where(OutboxEventModel.aggregate_id == user_id)
                .order_by(OutboxEventModel.aggregate_seq)
            )
        ).all()
        return {
            "status": user.status,
            "version": user.authorization_version,
            "holds": [(row.kind, row.source_ref) for row in holds],
            "events": [(row.name, row.payload) for row in events],
        }


def test_account_summaries_read_the_derived_columns(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    until = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
    case_id = uuid4()
    action_id = uuid4()

    async def scenario() -> tuple[UUID, dict[UUID, AccountSummary]]:
        suspended = await _seed_user(
            integration_session_maker,
            status="suspended",
            status_until=until,
            status_reason_code="P3",
            status_case_id=case_id,
            deletion_due_on=date(2026, 12, 17),
            authorization_version=4,
        )
        async with integration_session_maker() as session:
            session.add_all(
                [
                    _hold(suspended, "suspension", action_id, created_days_ago=2),
                    # A released hold and a hold of another kind never decide the appeal.
                    _hold(suspended, "suspension", uuid4(), released=True),
                    _hold(suspended, "ban", uuid4(), released=True),
                ]
            )
            await session.commit()
        async with integration_session_maker() as session:
            return suspended, dict(
                await UsersAccountReader(session).get_account_summaries([suspended, uuid4()])
            )

    user_id, summaries = asyncio.run(scenario())

    assert summaries == {
        user_id: AccountSummary(
            user_id=user_id,
            role="user",
            status="suspended",
            status_until=until,
            status_reason_code="P3",
            appeal_decision_id=action_id,
            deletion_due_on=date(2026, 12, 17),
            authorization_version=4,
        )
    }


def test_account_summary_of_an_unknown_user_is_none(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario() -> AccountSummary | None:
        async with integration_session_maker() as session:
            return await UsersAccountReader(session).get_account_summary(uuid4())

    assert asyncio.run(scenario()) is None


def test_languages_and_notification_profiles_read_the_profile(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    interest = uuid4()

    async def scenario() -> tuple[UUID, Any, Any]:
        user_id = await _seed_user(
            integration_session_maker,
            effective_language="kk",
            interest_ids=[interest],
            feed_mode="non_personalized",
        )
        async with integration_session_maker() as session:
            reader = UsersAccountReader(session)
            return (
                user_id,
                dict(await reader.get_languages([user_id, uuid4()])),
                dict(await reader.get_notification_profiles([user_id])),
            )

    user_id, languages, profiles = asyncio.run(scenario())

    assert languages == {user_id: "kk"}
    assert profiles == {
        user_id: NotificationProfile(
            user_id=user_id,
            status="active",
            language="kk",
            city_id=SEED_CITY_ID,
            category_ids=(interest,),
            non_personalized_feed=True,
        )
    }


def test_active_users_staff_and_erased_ids_are_listed(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario() -> tuple[dict[str, UUID], list[UUID], list[UUID], list[UUID], frozenset]:
        ids = {
            "active_a": await _seed_user(integration_session_maker),
            "active_b": await _seed_user(integration_session_maker),
            "banned": await _seed_user(integration_session_maker, status="banned"),
            "erased": await _seed_user(
                integration_session_maker,
                status="deleted",
                deleted_at=datetime.now(UTC),
                display_name=None,
                date_of_birth=None,
                city_id=None,
            ),
            "merged": await _seed_user(integration_session_maker, status="deleted"),
            "moderator": await _seed_user(integration_session_maker, role="moderator"),
            "admin": await _seed_user(integration_session_maker, role="admin"),
            "suspended_admin": await _seed_user(
                integration_session_maker, role="admin", status="suspended"
            ),
        }
        async with integration_session_maker() as session:
            reader = UsersAccountReader(session)
            first_page = list(await reader.list_active_user_ids(0, 1))
            all_active = list(await reader.list_active_user_ids(0, 10))
            staff = list(await reader.list_staff_user_ids(["admin", "moderator"]))
            erased = await reader.filter_erased(list(ids.values()) + [uuid4()])
        return ids, first_page, all_active, staff, erased

    ids, first_page, all_active, staff, erased = asyncio.run(scenario())

    assert all_active == sorted([ids["active_a"], ids["active_b"]])
    assert first_page == all_active[:1]
    assert staff == sorted([ids["moderator"], ids["admin"]])
    assert erased == frozenset({ids["erased"], ids["merged"]})


def test_a_merge_closes_the_provisional_account_with_a_hold_and_two_events(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(redis: Redis) -> tuple[UUID, UUID, dict[str, Any], dict[str, Any], Any]:
        provisional = await _seed_user(integration_session_maker, authorization_version=2)
        target = await _seed_user(integration_session_maker, authorization_version=5)
        async with integration_session_maker() as session:
            await _merge_service(redis).close_provisional_account(session, provisional, target)
            await SqlAlchemyUnitOfWork(session).commit()
        return (
            provisional,
            target,
            await _merge_facts(integration_session_maker, provisional),
            await _merge_facts(integration_session_maker, target),
            await redis.get(user_version_key(provisional)),
        )

    provisional, target, closed, kept, redis_version = asyncio.run(
        _with_redis(integration_settings, scenario)
    )

    assert (closed["status"], closed["version"]) == ("deleted", 3)
    assert closed["holds"] == [("merge", target)]
    (status_name, status_payload), (merged_name, merged_payload) = closed["events"]
    assert status_name == "users.user.status_changed"
    assert (
        status_payload["previous_status"],
        status_payload["status"],
        status_payload["cause"],
    ) == ("active", "deleted", "merge")
    assert merged_name == "users.user.merged"
    assert (merged_payload["user_id"], merged_payload["merged_into_user_id"]) == (
        str(provisional),
        str(target),
    )
    assert (kept["status"], kept["version"], kept["holds"], kept["events"]) == (
        "active",
        5,
        [],
        [],
    )
    assert redis_version == b"3"


def test_a_rolled_back_merge_leaves_no_hold_and_no_outbox_rows(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(redis: Redis) -> tuple[dict[str, Any], bytes | None]:
        provisional = await _seed_user(integration_session_maker, authorization_version=2)
        target = await _seed_user(integration_session_maker)
        async with integration_session_maker() as session:
            await _merge_service(redis).close_provisional_account(session, provisional, target)
            await SqlAlchemyUnitOfWork(session).rollback()
        return (
            await _merge_facts(integration_session_maker, provisional),
            await redis.get(user_version_key(provisional)),
        )

    facts, redis_version = asyncio.run(_with_redis(integration_settings, scenario))

    assert facts == {"status": "active", "version": 2, "holds": [], "events": []}
    assert redis_version is None


def test_a_deletion_pending_target_is_merged_and_the_reread_still_sees_it_pending(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(redis: Redis) -> tuple[str, dict[str, Any]]:
        provisional = await _seed_user(integration_session_maker)
        target = await _seed_user(
            integration_session_maker,
            status="deletion_requested",
            deletion_due_on=date.today() + timedelta(days=21),
        )
        async with integration_session_maker() as session:
            await _merge_service(redis).close_provisional_account(session, provisional, target)
            summary = await UsersAccountReader(session).get_account_summary(target)
            assert summary is not None
            await SqlAlchemyUnitOfWork(session).rollback()
        return summary.status, await _merge_facts(integration_session_maker, provisional)

    target_status, facts = asyncio.run(_with_redis(integration_settings, scenario))

    assert target_status == "deletion_requested"
    assert (facts["status"], facts["holds"], facts["events"]) == ("active", [], [])


def test_two_provisional_accounts_may_merge_into_the_same_account(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    async def scenario(redis: Redis) -> tuple[str, str]:
        target = await _seed_user(integration_session_maker)
        first = await _seed_user(integration_session_maker)
        second = await _seed_user(integration_session_maker)
        for provisional in (first, second):
            async with integration_session_maker() as session:
                await _merge_service(redis).close_provisional_account(session, provisional, target)
                await SqlAlchemyUnitOfWork(session).commit()
        return (
            (await _merge_facts(integration_session_maker, first))["status"],
            (await _merge_facts(integration_session_maker, second))["status"],
        )

    assert asyncio.run(_with_redis(integration_settings, scenario)) == ("deleted", "deleted")


@pytest.mark.parametrize(
    "case",
    ["same_account", "unknown_provisional", "unknown_target", "already_deleted", "target_deleted"],
)
def test_a_refused_merge_changes_nothing(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
    case: str,
) -> None:
    async def scenario(redis: Redis) -> dict[str, Any]:
        provisional = await _seed_user(
            integration_session_maker,
            status="deleted" if case == "already_deleted" else "active",
            authorization_version=2,
        )
        target = await _seed_user(
            integration_session_maker,
            status="deleted" if case == "target_deleted" else "active",
        )
        arguments = {
            "same_account": (provisional, provisional),
            "unknown_provisional": (uuid4(), target),
            "unknown_target": (provisional, uuid4()),
        }.get(case, (provisional, target))
        async with integration_session_maker() as session:
            with pytest.raises(AccountMergeNotAllowed):
                await _merge_service(redis).close_provisional_account(session, *arguments)
            await SqlAlchemyUnitOfWork(session).commit()
        return await _merge_facts(integration_session_maker, provisional)

    facts = asyncio.run(_with_redis(integration_settings, scenario))

    assert facts["version"] == 2
    assert (facts["holds"], facts["events"]) == ([], [])
