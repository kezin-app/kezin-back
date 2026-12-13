from collections.abc import Sequence, Set
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from app.common.pagination.schemas import SortingMethod
from app.modules.auth.domain.entities import AuthIdentity, AuthSession, StaffCredentials
from app.modules.auth.domain.enums import AuthIdentityProvider


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class AuthRepository(Protocol):
    """Auth tables (`auth_sessions`, `auth_identities`, `auth_staff_credentials`,
    `auth_user_activity_days`) on one SQLAlchemy session; never commits."""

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

    async def delete_account_identities(self, user_id: UUID, *, keep_ids: Set[UUID]) -> int:
        """Delete the user's identities except the ids in `keep_ids`; return how many."""
        ...

    async def delete_account_sessions(self, user_id: UUID, *, keep_ids: Set[UUID]) -> int:
        """Delete the user's sessions (any kind and state) except the ids in `keep_ids`;
        return how many."""
        ...

    async def delete_sessions_ended_before(self, cutoff: datetime, *, limit: int) -> int:
        """Delete at most `limit` sessions whose `expires_at` or `revoked_at` is before `cutoff`,
        skipping rows another transaction holds; return how many."""
        ...

    async def add_staff_credentials(
        self,
        *,
        user_id: UUID,
        email: str,
        setup_token_hash: str,
        setup_token_expires_at: datetime,
        is_emergency: bool,
    ) -> bool:
        """Insert the staff credentials of `user_id` with a setup link and no password; False,
        with nothing written and the transaction still usable, when the e-mail is taken or the
        account has credentials already (a concurrent insert waits for the other transaction
        and then answers False)."""
        ...

    async def lock_staff_credentials(self, user_id: UUID) -> StaffCredentials | None:
        """Lock and read the credentials row of the user, or None without one."""
        ...

    async def lock_staff_credentials_by_email(self, email: str) -> StaffCredentials | None:
        """Lock and read the credentials row of the lower-cased e-mail, or None without one."""
        ...

    async def lock_unknown_staff_email(self, email: str) -> None:
        """Serialize the sign-ins of an e-mail without a staff account until the transaction
        ends, as the credentials row lock does for a staff e-mail."""
        ...

    async def lock_staff_credentials_by_setup_token_hash(
        self, setup_token_hash: str
    ) -> StaffCredentials | None:
        """Lock and read the credentials row that holds the setup token hash, or None."""
        ...

    async def record_staff_sign_in_failure(
        self, user_id: UUID, *, failed_attempts: int, locked_until: datetime | None
    ) -> None:
        """Store the failed-attempt counter and the lock end (None keeps no lock)."""
        ...

    async def record_staff_sign_in_success(self, user_id: UUID, *, signed_in_at: datetime) -> None:
        """Reset the failed-attempt counter and the lock, and set `last_sign_in_at`."""
        ...

    async def set_staff_password(
        self, user_id: UUID, *, password_hash: str, password_set_at: datetime
    ) -> None:
        """Store the password, void the setup token, and clear the failed-attempt counter and the
        lock."""
        ...

    async def replace_setup_link(
        self, user_id: UUID, *, setup_token_hash: str, setup_token_expires_at: datetime
    ) -> None:
        """Store a new setup link and clear the password, the password time, the failed-attempt
        counter and the lock (Decision D-33). The disabled state stays."""
        ...

    async def set_staff_disabled_at(self, user_id: UUID, disabled_at: datetime | None) -> None: ...

    async def list_staff_credentials(self, user_ids: Sequence[UUID]) -> list[StaffCredentials]:
        """The credentials of the users that have any; no lock."""
        ...

    async def clear_expired_setup_tokens(self, now: datetime) -> int:
        """Clear the setup token hash and expiry of every row whose link expired at or before
        `now`; return how many rows changed."""
        ...

    async def delete_staff_credentials(self, user_id: UUID) -> int:
        """Delete the user's credentials row; return how many rows were deleted (0 or 1)."""
        ...
