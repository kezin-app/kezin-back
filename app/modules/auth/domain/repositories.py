from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from app.common.pagination.schemas import SortingMethod
from app.modules.auth.domain.account_link import PendingAccountLink
from app.modules.auth.domain.entities import AuthIdentity, AuthSession, LoginRequest
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.otp import OtpAttemptDecision, OtpLimitDecision, OtpPurpose, OtpRecord
from app.modules.auth.domain.registration import PendingRegistration


class AuthRepository(Protocol):
    """Auth tables (`auth_sessions`, `auth_identities`, `auth_user_activity_days`) on one
    SQLAlchemy session; never commits."""

    async def add_session(self, session: AuthSession) -> None: ...

    async def get_session(self, session_id: UUID) -> AuthSession | None: ...

    async def get_session_by_refresh_hash_for_update(
        self, refresh_token_hash: str
    ) -> AuthSession | None: ...

    async def get_session_by_previous_refresh_hash_for_update(
        self, refresh_token_hash: str
    ) -> AuthSession | None: ...

    async def lock_active_session_ids(self, user_id: UUID) -> list[UUID]:
        """Lock the user's sessions that are not revoked, in ascending id order."""
        ...

    async def lock_active_app_session_ids(self, user_id: UUID, *, now: datetime) -> list[UUID]:
        """Lock the user's `app` sessions that are neither revoked nor expired at `now`, in
        ascending id order."""
        ...

    async def revoke_sessions(
        self,
        session_ids: Sequence[UUID],
        *,
        revoked_at: datetime,
        reason: str,
        revoked_by_session_id: UUID | None,
    ) -> list[UUID]:
        """Revoke the sessions that are not revoked yet; return their ids in ascending order."""
        ...

    async def rotate_refresh_token(
        self,
        session_id: UUID,
        *,
        refresh_token_hash: str,
        previous_refresh_token_hash: str,
        scope: str,
        expires_at: datetime,
        last_active_at: datetime,
    ) -> None: ...

    async def count_active_sessions(self, user_id: UUID, *, now: datetime) -> int:
        """`app` sessions of the user that are neither revoked nor expired at `now`."""
        ...

    async def list_active_sessions(
        self,
        user_id: UUID,
        *,
        now: datetime,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> list[AuthSession]:
        """A page of the active `app` sessions, ordered by the sort key, then by id in the same
        direction; `sort_key` is `created_at` or `last_active_at`, any other key raises
        INVALID_SORT_KEY."""
        ...

    async def get_phone(self, user_id: UUID) -> str | None:
        """The E.164 subject of the user's `phone` identity, or None without one."""
        ...

    async def find_identity_user_id(
        self, provider: AuthIdentityProvider, subject: str
    ) -> UUID | None:
        """The account bound to the identity `(provider, subject)`, or None."""
        ...

    async def delete_identity(self, provider: AuthIdentityProvider, subject: str) -> None:
        """Delete the `auth_identities` row of `(provider, subject)`, if any."""
        ...

    async def add_identity(
        self,
        *,
        user_id: UUID,
        provider: AuthIdentityProvider,
        subject: str,
        email: str | None,
        verified_at: datetime,
    ) -> bool:
        """Insert an `auth_identities` row; False, with nothing written and the transaction still
        usable, when `(provider, subject)` is bound already (a concurrent insert waits for the
        other transaction and then answers False)."""
        ...

    async def bind_phone_identity(
        self, *, user_id: UUID, phone: str, verified_at: datetime
    ) -> bool:
        """Insert the user's `phone` identity; False, with nothing written and the transaction
        still usable, when the phone is bound already or the user already has a phone (either
        unique key; a concurrent insert waits for the other transaction and then answers
        False)."""
        ...

    async def lock_identity_changes(self, user_id: UUID) -> None:
        """Serialize, until the end of the transaction, every identity change of the user (phone
        verification and account link): a transaction-scoped advisory lock keyed by the user id,
        so a phone can never be bound to an account that a concurrent link is closing."""
        ...

    async def lock_identities(self, user_ids: Sequence[UUID]) -> list[AuthIdentity]:
        """Lock every `auth_identities` row of the users, in ascending row id order."""
        ...

    async def move_identities(
        self,
        *,
        from_user_id: UUID,
        to_user_id: UUID,
        providers: Sequence[AuthIdentityProvider],
    ) -> None:
        """Rebind the `from_user_id` identities of `providers` to `to_user_id`."""
        ...

    async def add_activity_day(self, *, day: date, user_id: UUID, is_kz: bool) -> None:
        """Insert the user's `auth_user_activity_days` row for `day`; an existing row is kept
        unchanged."""
        ...

    async def delete_activity_days_before(self, day: date) -> int:
        """Delete the activity rows whose day is before `day`; return how many were deleted."""
        ...


class OtpStore(Protocol):
    """SMS code state in Redis (auth.md §2.5). A Redis failure or an entry that cannot be read
    raises DEPENDENCY_UNAVAILABLE; a limit is never skipped."""

    async def reserve_code_request(
        self, record: OtpRecord, *, client_instance: str, now: datetime
    ) -> OtpLimitDecision:
        """Apply `decide_code_request` to the number of `record` and the device atomically.

        Accepted: record the request in the number and device counters, set the resend marker
        and store `record` until its expiry. Refused: record nothing, but write the block the
        decision sets. Purpose-agnostic: sign-in and phone verification share the counters.
        """
        ...

    async def delete_code(self, otp_request_id: UUID) -> None: ...

    async def attempt_code(
        self,
        otp_request_id: UUID,
        *,
        purpose: OtpPurpose,
        code_matches: Callable[[str], bool],
        now: datetime,
        owner: UUID | None = None,
    ) -> OtpAttemptDecision:
        """Apply `decide_code_attempt` to the stored record atomically (`owner`: the user a
        `verify_phone` code was issued to, None for sign-in): the attempt decrement,
        the deletion on the third wrong code and the single-use deletion on success happen in
        one Redis transaction, so two concurrent attempts never both use one attempt or one
        code."""
        ...


class RegistrationTokenStore(Protocol):
    """`auth:registration:{token_hash}` in Redis (auth.md §2.5, Q-E2-1). A Redis failure or an
    entry that cannot be read raises DEPENDENCY_UNAVAILABLE."""

    async def save(
        self, token_hash: str, registration: PendingRegistration, *, now: datetime
    ) -> None:
        """Keep `registration` under the token's hash until `registration.expires_at`."""
        ...

    async def take(self, token_hash: str) -> PendingRegistration | None:
        """Read and delete in one atomic step (GETDEL): single use; None when unknown, used
        or expired."""
        ...


class AccountLinkStore(Protocol):
    """`auth:link:{token_hash}` in Redis (auth.md §2.5). A Redis failure or an entry that cannot
    be read raises DEPENDENCY_UNAVAILABLE."""

    async def save(self, token_hash: str, link: PendingAccountLink, *, now: datetime) -> None:
        """Keep `link` under the token's hash until `link.expires_at`."""
        ...

    async def take(self, token_hash: str) -> PendingAccountLink | None:
        """Read and delete in one atomic step (GETDEL): single use; None when unknown, used or
        expired."""
        ...


class LoginRequestStore(Protocol):
    async def delete_pending_logins(self, user_id: UUID, client_device_id: str) -> None: ...

    async def create_login_request(
        self,
        *,
        request_id: str,
        user_id: UUID,
        client_device_id: str,
        platform: str,
        device_label: str | None,
        app_version: str | None,
        otp_hash: str,
        attempts_left: int,
        expires_at: datetime,
        created_at: datetime,
    ) -> None: ...

    async def get_login_request(self, request_id: str) -> LoginRequest | None: ...

    async def mark_login_consumed(self, request_id: str, consumed_at: datetime) -> None: ...

    async def update_login_attempts(self, request_id: str, attempts_left: int) -> None: ...

    async def delete_login_request(self, request_id: str) -> None: ...
