from collections.abc import Callable
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.auth.domain.entities import LoginRequest
from app.modules.auth.domain.rules.account_link import PendingAccountLink
from app.modules.auth.domain.rules.otp import (
    OtpAttemptDecision,
    OtpLimitDecision,
    OtpPurpose,
    OtpRecord,
)
from app.modules.auth.domain.rules.registration import PendingRegistration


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
