"""Identity ports. Owner: auth. Consumer: users (registration, `/v1/users/me`, staff views)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

IdentityProvider = Literal["phone", "apple", "google"]


@dataclass(frozen=True)
class PendingIdentity:
    provider: IdentityProvider
    identity_hash: str  # HMAC of phone or provider+subject; users flags it for 30 days
    phone_e164: str | None  # set for provider "phone"
    email: str | None


class RegistrationTokenInvalid(Exception):
    """REGISTRATION_TOKEN_INVALID (410)."""


class IdentityAlreadyBound(Exception):
    """IDENTITY_ALREADY_REGISTERED (409)."""


class RegistrationIdentityService(Protocol):
    """Writing port: uses the caller's `AsyncSession` and never commits.

    Raises `RegistrationTokenInvalid`, `IdentityAlreadyBound`. Lock order: users row (caller,
    just inserted) -> Redis `auth:registration:{token_hash}` consumed with an atomic GETDEL
    (single use; spent even if the caller later rolls back) -> `auth_identities` insert.
    Emits nothing.
    """

    async def consume_registration_token(
        self, session: AsyncSession, token: str
    ) -> PendingIdentity: ...  # single use

    async def bind_identity(
        self, session: AsyncSession, user_id: UUID, identity: PendingIdentity
    ) -> None: ...


@dataclass(frozen=True)
class PhoneStatus:
    phone_verified: bool
    phone_e164: str | None


class IdentityReader(Protocol):
    async def get_sign_in_methods(self, user_id: UUID) -> tuple[IdentityProvider, ...]: ...

    async def get_phone_status(self, user_ids: Sequence[UUID]) -> Mapping[UUID, PhoneStatus]: ...

    async def find_user_id_by_phone(
        self, phone_e164: str
    ) -> UUID | None: ...  # staff search (BRQ-13 S3)

    async def get_identity_hashes(
        self, user_id: UUID
    ) -> tuple[str, ...]: ...  # 30-day flag (BRQ-01 A15, BRQ-13 A7)

    async def get_phone(self, user_id: UUID) -> str | None: ...  # full phone, Admin view only

    async def get_phone_last4(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, str | None]: ...  # masked phone in staff lists
