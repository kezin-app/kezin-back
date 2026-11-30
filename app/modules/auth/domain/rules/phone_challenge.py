"""Phone challenge rules (BRQ-13 A12; auth.md §2.5 `auth:phone_challenge:{challenge_id}`).

A challenge is a 6-digit code sent to the phone registered on the account. It lives 30 minutes
and allows 5 wrong codes; a matching code spends it.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final
from uuid import UUID

PHONE_CHALLENGE_TTL: Final = timedelta(minutes=30)
PHONE_CHALLENGE_ATTEMPTS: Final = 5


@dataclass(frozen=True, slots=True)
class PhoneChallengeRecord:
    """`auth:phone_challenge:{challenge_id}`: the user the code was sent to, the HMAC of the
    code, the wrong codes still allowed, and when the code was sent."""

    challenge_id: UUID
    user_id: UUID
    code_hash: str
    attempts_left: int
    sent_at: datetime

    @property
    def expires_at(self) -> datetime:
        return self.sent_at + PHONE_CHALLENGE_TTL


class ChallengeAttemptOutcome(StrEnum):
    VERIFIED = "verified"
    INVALID = "invalid"
    EXHAUSTED = "exhausted"
    EXPIRED = "expired"
    NOT_FOUND = "not_found"


@dataclass(frozen=True, slots=True)
class ChallengeAttemptDecision:
    """The result of one code attempt. `replacement` is the record the store keeps after a wrong
    code that leaves attempts; every other outcome deletes the record (or finds none)."""

    outcome: ChallengeAttemptOutcome
    replacement: PhoneChallengeRecord | None = None

    @property
    def deletes_record(self) -> bool:
        return self.outcome in (
            ChallengeAttemptOutcome.VERIFIED,
            ChallengeAttemptOutcome.EXHAUSTED,
            ChallengeAttemptOutcome.EXPIRED,
        )


def decide_challenge_attempt(
    record: PhoneChallengeRecord | None,
    *,
    code_matches: Callable[[str], bool],
    now: datetime,
) -> ChallengeAttemptDecision:
    """Apply one attempt: an unknown or spent record is NOT_FOUND; one past its 30 minutes is
    EXPIRED (no attempt spent); a matching code is VERIFIED (single use); a wrong code spends one
    attempt and the fifth wrong code is EXHAUSTED (the challenge is spent)."""
    if record is None:
        return ChallengeAttemptDecision(ChallengeAttemptOutcome.NOT_FOUND)
    if now >= record.expires_at:
        return ChallengeAttemptDecision(ChallengeAttemptOutcome.EXPIRED)
    if record.attempts_left <= 0:
        # A stored record never keeps zero attempts; treat one as spent, never as a free try.
        return ChallengeAttemptDecision(ChallengeAttemptOutcome.EXHAUSTED)
    if code_matches(record.code_hash):
        return ChallengeAttemptDecision(ChallengeAttemptOutcome.VERIFIED)
    attempts_left = record.attempts_left - 1
    if attempts_left == 0:
        return ChallengeAttemptDecision(ChallengeAttemptOutcome.EXHAUSTED)
    return ChallengeAttemptDecision(
        ChallengeAttemptOutcome.INVALID,
        replacement=replace(record, attempts_left=attempts_left),
    )
