from datetime import timedelta
from typing import Final

from app.common.clock import Clock, utc_now
from app.modules.users.domain.entities import IdentityFlagExpiry
from app.modules.users.domain.interfaces.repositories import IdentityFlagRepository

DECIDED_AGE_REVIEW_RETENTION: Final = timedelta(days=30)


class ExpireIdentityFlagsUseCase:
    """`users.expire_identity_flags` (users.md §7, as amended by users story 3-3).

    Deletes the age reviews decided more than 30 days ago, then the flags past `flagged_until`
    that no review references, together with their stored dates of birth. A flag with an open
    or recently decided review stays until its reviews are gone. The worker commits.
    """

    def __init__(self, flags: IdentityFlagRepository, *, clock: Clock = utc_now) -> None:
        self._flags = flags
        self._clock = clock

    async def execute(self) -> IdentityFlagExpiry:
        now = self._clock()
        reviews = await self._flags.delete_age_reviews_decided_before(
            now - DECIDED_AGE_REVIEW_RETENTION
        )
        flags = await self._flags.delete_unreviewed_flags_expired_by(now)
        return IdentityFlagExpiry(age_reviews_deleted=reviews, flags_deleted=flags)
