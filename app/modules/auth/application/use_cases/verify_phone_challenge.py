import logging
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.phone_challenge import PhoneChallengeExpired
from app.modules.auth.domain.interfaces.integrations import OtpCodeHasher
from app.modules.auth.domain.interfaces.stores import PhoneChallengeStore
from app.modules.auth.domain.rules.phone_challenge import ChallengeAttemptOutcome

logger = logging.getLogger(__name__)


class VerifyPhoneChallengeUseCase:
    """`PhoneChallengeService.verify` (BRQ-13 A12): never commits and writes no PostgreSQL row.

    One atomic attempt on the Redis record: True for a matching code (the challenge is spent), False for a
    wrong code (one of 5 attempts is spent; the fifth wrong code spends the challenge too). An
    unknown, spent or older-than-30-minutes challenge raises `PhoneChallengeExpired`, so after the
    fifth wrong code every further attempt raises it. The code is never logged. A Redis failure is
    DEPENDENCY_UNAVAILABLE.
    """

    def __init__(
        self,
        store: PhoneChallengeStore,
        code_hasher: OtpCodeHasher,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._store = store
        self._code_hasher = code_hasher
        self._clock = clock

    async def execute(self, challenge_id: UUID, code: str) -> bool:
        decision = await self._store.attempt(
            challenge_id,
            code_matches=lambda code_hash: self._code_hasher.matches(code, code_hash),
            now=self._clock(),
        )
        outcome = decision.outcome
        if outcome in (ChallengeAttemptOutcome.EXPIRED, ChallengeAttemptOutcome.NOT_FOUND):
            raise PhoneChallengeExpired()
        if outcome is ChallengeAttemptOutcome.EXHAUSTED:
            logger.warning("phone_challenge_exhausted challenge_id=%s", challenge_id)
        return outcome is ChallengeAttemptOutcome.VERIFIED
