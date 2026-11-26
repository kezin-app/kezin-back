"""Auth implementation of the `IdentityReader` port (`app/common/contracts/identity.py`).

Reads `auth_identities` on the request session (BRQ-01 R5, R6; BRQ-13 S3, R7). Consumers: users
(`/v1/users/me`, eligibility, staff search and views, the 30-day identity flag); events and
participations read the phone status for PHONE_VERIFICATION_REQUIRED (R6).
"""

from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.identity import IdentityProvider, IdentityReader, PhoneStatus
from app.common.rate_limit.hashing import IdentifierHasher
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.rules.otp import phone_last4
from app.modules.auth.domain.rules.registration import identity_hash_input
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import AuthIdentityModel

# The order sign-in methods are listed in: phone first, then the providers.
_PROVIDER_ORDER: tuple[IdentityProvider, ...] = ("phone", "apple", "google")
_PHONE = AuthIdentityProvider.PHONE.value


class AuthIdentityReader(IdentityReader):
    def __init__(self, session: AsyncSession, identifiers: IdentifierHasher) -> None:
        self._session = session
        self._identifiers = identifiers

    async def get_sign_in_methods(self, user_id: UUID) -> tuple[IdentityProvider, ...]:
        result = await self._session.execute(
            select(AuthIdentityModel.provider).where(AuthIdentityModel.user_id == user_id)
        )
        providers = set(result.scalars().all())
        return tuple(provider for provider in _PROVIDER_ORDER if provider in providers)

    async def get_phone_status(self, user_ids: Sequence[UUID]) -> Mapping[UUID, PhoneStatus]:
        phones = await self._phones(user_ids)
        return {
            user_id: PhoneStatus(phone_verified=user_id in phones, phone_e164=phones.get(user_id))
            for user_id in user_ids
        }

    async def find_user_id_by_phone(self, phone_e164: str) -> UUID | None:
        result = await self._session.execute(
            select(AuthIdentityModel.user_id).where(
                AuthIdentityModel.provider == _PHONE, AuthIdentityModel.subject == phone_e164
            )
        )
        return result.scalar_one_or_none()

    async def get_identity_hashes(self, user_id: UUID) -> tuple[str, ...]:
        result = await self._session.execute(
            select(AuthIdentityModel.provider, AuthIdentityModel.subject)
            .where(AuthIdentityModel.user_id == user_id)
            .order_by(AuthIdentityModel.provider)
        )
        return tuple(
            self._identifiers.digest(
                identity_hash_input(AuthIdentityProvider(row.provider), row.subject)
            )
            for row in result
        )

    async def get_phone(self, user_id: UUID) -> str | None:
        return (await self._phones([user_id])).get(user_id)

    async def get_phone_last4(self, user_ids: Sequence[UUID]) -> Mapping[UUID, str | None]:
        phones = await self._phones(user_ids)
        return {
            user_id: phone_last4(phones[user_id]) if user_id in phones else None
            for user_id in user_ids
        }

    async def _phones(self, user_ids: Sequence[UUID]) -> dict[UUID, str]:
        if not user_ids:
            return {}
        result = await self._session.execute(
            select(AuthIdentityModel.user_id, AuthIdentityModel.subject).where(
                AuthIdentityModel.user_id.in_(set(user_ids)),
                AuthIdentityModel.provider == _PHONE,
            )
        )
        return {row.user_id: row.subject for row in result}
