import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.account_merge import AccountMergeNotAllowed
from app.common.contracts.accounts import AccountSummary
from app.common.contracts.people import PersonRefValue
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserModel,
    UserProfileModel,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyUserRepository,
)
from app.modules.users.public.account_merge_service import InterimAccountMergeService
from app.modules.users.public.account_reader import InterimAccountReader
from app.modules.users.public.person_reader import InterimPersonReader

pytestmark = pytest.mark.integration


def _merge_service() -> InterimAccountMergeService:
    return InterimAccountMergeService(SqlAlchemyUserRepository)


async def _seed_user(
    session_maker: async_sessionmaker[AsyncSession],
    *,
    role: str = "user",
    status: str = "active",
    authorization_version: int = 1,
    full_name: str | None = None,
) -> UUID:
    user_id = uuid4()
    now = datetime.now(UTC)
    async with session_maker() as session:
        # A placeholder e-mail satisfies the template `email NOT NULL` (auth-design.md).
        session.add(
            UserModel(
                id=user_id,
                email=f"{user_id.hex}@seed.invalid",
                role=role,
                status=status,
                authorization_version=authorization_version,
                is_verified=True,
                created_at=now,
            )
        )
        await session.flush()
        if full_name is not None:
            session.add(
                UserProfileModel(
                    user_id=user_id,
                    full_name=full_name,
                    created_at=now,
                    updated_at=now,
                )
            )
        await session.commit()
    return user_id


def test_account_summary_of_a_blocked_template_user_is_banned(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario() -> tuple[UUID, AccountSummary | None]:
        user_id = await _seed_user(
            integration_session_maker, role="admin", status="blocked", authorization_version=4
        )
        async with integration_session_maker() as session:
            return user_id, await InterimAccountReader(session).get_account_summary(user_id)

    user_id, summary = asyncio.run(scenario())

    assert summary == AccountSummary(
        user_id=user_id,
        role="admin",
        status="banned",
        status_until=None,
        status_reason_code=None,
        status_case_id=None,
        deletion_due_on=None,
        authorization_version=4,
    )


def test_account_summary_of_an_unknown_user_is_none(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario() -> AccountSummary | None:
        async with integration_session_maker() as session:
            return await InterimAccountReader(session).get_account_summary(uuid4())

    assert asyncio.run(scenario()) is None


def test_person_refs_read_the_profile_name_and_skip_unknown_ids(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario() -> tuple[UUID, UUID, dict[UUID, PersonRefValue]]:
        named = await _seed_user(integration_session_maker, full_name="Aliya")
        unnamed = await _seed_user(integration_session_maker, status="deleted")
        async with integration_session_maker() as session:
            refs = await InterimPersonReader(session).get_person_refs([named, unnamed, uuid4()])
        return named, unnamed, dict(refs)

    named, unnamed, refs = asyncio.run(scenario())

    assert refs == {
        named: PersonRefValue(
            user_id=named, display_name="Aliya", avatar=None, is_deleted=False, is_commercial=False
        ),
        unnamed: PersonRefValue(
            user_id=unnamed, display_name="", avatar=None, is_deleted=True, is_commercial=False
        ),
    }


async def _status_and_version(
    session_maker: async_sessionmaker[AsyncSession], user_id: UUID
) -> tuple[str, int]:
    async with session_maker() as session:
        row = (
            await session.execute(
                select(UserModel.status, UserModel.authorization_version).where(
                    UserModel.id == user_id
                )
            )
        ).one()
        return row.status, row.authorization_version


def test_close_provisional_account_deletes_it_in_the_callers_transaction(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario() -> tuple[tuple[str, int], tuple[str, int]]:
        provisional = await _seed_user(integration_session_maker, authorization_version=2)
        kept = await _seed_user(integration_session_maker, authorization_version=5)
        async with integration_session_maker() as session:
            await _merge_service().close_provisional_account(session, provisional, kept)
            await session.commit()
        return (
            await _status_and_version(integration_session_maker, provisional),
            await _status_and_version(integration_session_maker, kept),
        )

    provisional_state, kept_state = asyncio.run(scenario())

    assert provisional_state == ("deleted", 3)
    assert kept_state == ("active", 5)


def test_close_provisional_account_rolls_back_with_the_caller(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario() -> tuple[str, int]:
        provisional = await _seed_user(integration_session_maker, authorization_version=2)
        kept = await _seed_user(integration_session_maker)
        async with integration_session_maker() as session:
            await _merge_service().close_provisional_account(session, provisional, kept)
            await session.rollback()
        return await _status_and_version(integration_session_maker, provisional)

    assert asyncio.run(scenario()) == ("active", 2)


def test_account_summaries_read_every_known_user_in_one_call(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    async def scenario() -> tuple[UUID, UUID, dict[UUID, AccountSummary]]:
        active = await _seed_user(integration_session_maker, authorization_version=2)
        blocked = await _seed_user(integration_session_maker, role="super_admin", status="blocked")
        async with integration_session_maker() as session:
            summaries = await InterimAccountReader(session).get_account_summaries(
                [active, blocked, uuid4()]
            )
        return active, blocked, dict(summaries)

    active, blocked, summaries = asyncio.run(scenario())

    assert set(summaries) == {active, blocked}
    assert (summaries[active].role, summaries[active].status) == ("user", "active")
    assert summaries[active].authorization_version == 2
    assert (summaries[blocked].role, summaries[blocked].status) == ("super_admin", "banned")


@pytest.mark.parametrize(
    "case", ["same_account", "unknown_provisional", "unknown_target", "already_deleted"]
)
def test_close_provisional_account_is_refused(
    integration_session_maker: async_sessionmaker[AsyncSession],
    case: str,
) -> None:
    async def scenario() -> tuple[str, int]:
        provisional = await _seed_user(
            integration_session_maker,
            status="deleted" if case == "already_deleted" else "active",
            authorization_version=2,
        )
        kept = await _seed_user(integration_session_maker)
        arguments = {
            "same_account": (provisional, provisional),
            "unknown_provisional": (uuid4(), kept),
            "unknown_target": (provisional, uuid4()),
            "already_deleted": (provisional, kept),
        }[case]
        async with integration_session_maker() as session:
            with pytest.raises(AccountMergeNotAllowed):
                await _merge_service().close_provisional_account(session, *arguments)
            await session.commit()
        return await _status_and_version(integration_session_maker, provisional)

    expected_status = "deleted" if case == "already_deleted" else "active"
    assert asyncio.run(scenario()) == (expected_status, 2)
