"""`IdentityReader` over `auth_identities` on PostgreSQL (story 2-7; BRQ-01 R5, R6; BRQ-13 S3,
R7), resolved through the composition root."""

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.identity import PhoneStatus
from app.common.rate_limit.hashing import IdentifierHasher
from app.core.dependencies import get_identity_reader
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.rules.registration import identity_hash_input
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import AuthIdentityModel
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)

pytestmark = pytest.mark.integration

PHONE = "+77010000042"
APPLE_SUBJECT = "001234.synthetic-reader.0001"


def test_the_reader_answers_phone_state_sign_in_methods_and_identity_hashes(
    integration_settings: Any, integration_session_maker: async_sessionmaker[AsyncSession]
) -> None:
    with_phone, provider_only, unknown = uuid4(), uuid4(), uuid4()

    async def scenario() -> tuple[Any, ...]:
        now = datetime.now(UTC)
        async with integration_session_maker() as session:
            session.add_all(
                [
                    AuthIdentityModel(
                        user_id=with_phone, provider="phone", subject=PHONE, verified_at=now
                    ),
                    AuthIdentityModel(
                        user_id=with_phone,
                        provider="apple",
                        subject=APPLE_SUBJECT,
                        verified_at=now,
                    ),
                    AuthIdentityModel(
                        user_id=provider_only,
                        provider="google",
                        subject="synthetic-google-reader",
                        verified_at=now,
                    ),
                ]
            )
            await session.commit()
        async with integration_session_maker() as session:
            reader = get_identity_reader(session)
            ids = [with_phone, provider_only, unknown]
            return (
                await reader.get_phone_status(ids),
                await reader.get_sign_in_methods(with_phone),
                await reader.get_sign_in_methods(provider_only),
                await reader.get_sign_in_methods(unknown),
                await reader.find_user_id_by_phone(PHONE),
                await reader.find_user_id_by_phone("+77010000043"),
                await reader.get_phone(with_phone),
                await reader.get_phone(provider_only),
                await reader.get_phone_last4(ids),
                await reader.get_identity_hashes(with_phone),
                await reader.get_phone_status([]),
            )

    (
        status,
        methods,
        provider_methods,
        unknown_methods,
        found,
        not_found,
        phone,
        no_phone,
        last4,
        hashes,
        empty,
    ) = asyncio.run(scenario())

    assert status == {
        with_phone: PhoneStatus(phone_verified=True, phone_e164=PHONE),
        provider_only: PhoneStatus(phone_verified=False, phone_e164=None),
        unknown: PhoneStatus(phone_verified=False, phone_e164=None),
    }
    assert (methods, provider_methods, unknown_methods) == (("phone", "apple"), ("google",), ())
    assert (found, not_found) == (with_phone, None)
    assert (phone, no_phone) == (PHONE, None)
    assert last4 == {with_phone: "0042", provider_only: None, unknown: None}
    hasher = IdentifierHasher(integration_settings.auth_identifier_hmac_key)
    assert set(hashes) == {
        hasher.digest(identity_hash_input(AuthIdentityProvider.PHONE, PHONE)),
        hasher.digest(identity_hash_input(AuthIdentityProvider.APPLE, APPLE_SUBJECT)),
    }
    assert empty == {}
    assert isinstance(found, UUID)


def test_binding_a_phone_answers_false_on_either_unique_key_and_the_transaction_survives(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    owner, other = uuid4(), uuid4()

    async def scenario() -> tuple[bool, bool, bool, bool, list[Any]]:
        now = datetime.now(UTC)
        async with integration_session_maker() as session:
            repository = SqlAlchemyAuthRepository(session)
            first = await repository.bind_phone_identity(
                user_id=owner, phone=PHONE, verified_at=now
            )
            phone_taken = await repository.bind_phone_identity(
                user_id=other, phone=PHONE, verified_at=now
            )
            owner_has_phone = await repository.bind_phone_identity(
                user_id=owner, phone="+77010000043", verified_at=now
            )
            free = await repository.bind_phone_identity(
                user_id=other, phone="+77010000044", verified_at=now
            )
            await session.commit()
        async with integration_session_maker() as session:
            locked = await SqlAlchemyAuthRepository(session).lock_identities([owner, other])
            await session.rollback()
        return first, phone_taken, owner_has_phone, free, locked

    first, phone_taken, owner_has_phone, free, locked = asyncio.run(scenario())

    assert (first, phone_taken, owner_has_phone, free) == (True, False, False, True)
    assert {(i.user_id, i.subject) for i in locked} == {
        (owner, PHONE),
        (other, "+77010000044"),
    }


def test_auth_identities_has_exactly_the_unique_keys_bind_phone_identity_relies_on(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    """`bind_phone_identity` uses ON CONFLICT DO NOTHING without a target; a new unique key on
    the table would be absorbed silently, so it must fail here first."""

    async def query() -> set[str]:
        async with integration_session_maker() as session:
            result = await session.execute(
                text(
                    "SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                    "WHERE i.indrelid = 'auth_identities'::regclass "
                    "AND i.indisunique AND NOT i.indisprimary"
                )
            )
            return set(result.scalars().all())

    assert asyncio.run(query()) == {
        "uq_auth_identities_provider_subject",
        "uq_auth_identities_user_provider",
    }


def test_identity_changes_of_one_user_are_serialized_until_the_transaction_ends(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    user_id, other = uuid4(), uuid4()

    async def scenario() -> tuple[bool, bool, bool]:
        async with integration_session_maker() as holder, integration_session_maker() as waiter:
            await SqlAlchemyAuthRepository(holder).lock_identity_changes(user_id)
            await waiter.execute(text("SET LOCAL lock_timeout = '200ms'"))
            try:
                await SqlAlchemyAuthRepository(waiter).lock_identity_changes(user_id)
                blocked = False
            except DBAPIError:
                blocked = True
            await waiter.rollback()
            # Another user's changes are not blocked.
            await SqlAlchemyAuthRepository(waiter).lock_identity_changes(other)
            other_free = True
            await waiter.rollback()
            await holder.commit()
            # Released at the end of the holder's transaction.
            await waiter.execute(text("SET LOCAL lock_timeout = '200ms'"))
            await SqlAlchemyAuthRepository(waiter).lock_identity_changes(user_id)
            released = True
            await waiter.rollback()
            return blocked, other_free, released

    assert asyncio.run(scenario()) == (True, True, True)
