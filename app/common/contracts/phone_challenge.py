"""Phone challenge port. Owner: auth. Consumer: users (data-subject request verification from
the registered phone, BRQ-13 A12).

The challenge lives in Redis (`auth:phone_challenge:{id}`, auth.md §2.5), not in a table (DEC-C3).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class PhoneChallenge:
    challenge_id: UUID
    expires_at: datetime  # 30 minutes


class PhoneChallengeNoPhone(Exception):  # ADMIN_DSR_PHONE_MISSING (409)
    pass


class PhoneChallengeExpired(Exception):  # ADMIN_DSR_VERIFICATION_EXPIRED (410)
    pass


class PhoneChallengeDeliveryFailed(Exception):  # DEPENDENCY_UNAVAILABLE (503)
    pass


class PhoneChallengeService(Protocol):
    """Writing port: uses the caller's `AsyncSession` and never commits.

    Raises `PhoneChallengeNoPhone`, `PhoneChallengeExpired`, `PhoneChallengeDeliveryFailed`.
    Lock order: `user_data_subject_requests` row (caller); the challenge itself is in Redis
    (DEC-C3). Emits nothing; the SMS provider call happens inside `send_code`.
    """

    async def send_code(
        self, session: AsyncSession, user_id: UUID
    ) -> PhoneChallenge: ...  # SMS to the registered phone, 6 digits

    async def verify(
        self, session: AsyncSession, challenge_id: UUID, code: str
    ) -> bool: ...  # 5 attempts
