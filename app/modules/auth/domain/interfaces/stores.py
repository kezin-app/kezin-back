from collections.abc import Callable
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.auth.domain.rules.account_link import PendingAccountLink
from app.modules.auth.domain.rules.otp import (
    OtpAttemptDecision,
    OtpLimitDecision,
    OtpPurpose,
    OtpRecord,
)
from app.modules.auth.domain.rules.phone_challenge import (
    ChallengeAttemptDecision,
    PhoneChallengeRecord,
)
from app.modules.auth.domain.rules.registration import PendingRegistration
from app.modules.auth.domain.rules.staff_sign_in import FailedAttemptOutcome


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


class PhoneChallengeStore(Protocol):
    """`auth:phone_challenge:{challenge_id}` in Redis (auth.md §2.5). A Redis failure or an entry
    that cannot be read raises DEPENDENCY_UNAVAILABLE."""

    async def save(self, record: PhoneChallengeRecord, *, now: datetime) -> None:
        """Keep `record` until `record.expires_at`."""
        ...

    async def delete(self, challenge_id: UUID) -> None: ...

    async def attempt(
        self,
        challenge_id: UUID,
        *,
        code_matches: Callable[[str], bool],
        now: datetime,
    ) -> ChallengeAttemptDecision:
        """Apply `decide_challenge_attempt` to the stored record atomically: the attempt
        decrement and the deletion on success, exhaustion or expiry happen in one Redis
        transaction, so two concurrent attempts never both use one attempt or one code."""
        ...


class StaffActivityStore(Protocol):
    """`auth:staff_activity:{session_id}` in Redis (auth.md §2.5): the time of the last
    authenticated staff request, kept for 30 minutes. A Redis failure raises
    DEPENDENCY_UNAVAILABLE."""

    async def record(self, session_id: UUID, *, at: datetime) -> None:
        """Set the activity time of the session and restart the 30-minute lifetime."""
        ...

    async def get(self, session_id: UUID) -> datetime | None:
        """The last activity time, or None when the key is absent (the session is idle). An
        entry that cannot be read raises, it is never None."""
        ...

    async def touch(self, session_id: UUID, *, at: datetime) -> bool:
        """Record activity only while the key still exists, so an idle session is never
        revived by a late request. False when the key is absent."""
        ...


class UnknownEmailAttemptStore(Protocol):
    """Failed staff sign-ins of an e-mail without a staff account, in Redis under a hash of the
    normalized e-mail, so it locks like a staff e-mail (BRQ-13 A16, D-39). A Redis failure or an
    entry that cannot be read raises."""

    async def get(self, email: str) -> FailedAttemptOutcome | None:
        """The count and lock of the normalized e-mail, or None without a failure."""
        ...

    async def save(self, email: str, attempts: FailedAttemptOutcome) -> None:
        """Store the count and lock and restart their lifetime."""
        ...
