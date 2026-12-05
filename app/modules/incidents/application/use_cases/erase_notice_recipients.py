from typing import Final

from app.common.clock import Clock, utc_now
from app.modules.incidents.domain.interfaces.repositories import NoticeRecipientRepository
from app.modules.incidents.domain.rules.notice_retention import recipients_erasable_closed_before

BATCH_SIZE: Final = 1000


class EraseNoticeRecipientsUseCase:
    """`incidents.erase_notice_recipients` (incidents.md §2.3; Decision D-27; SPEC CAP-8,
    DEC-I1).

    Notices of incidents closed more than 12 months ago lose their `user_ids` (set to '{}');
    `recipients_count`, channels and texts stay. The clock is read once and gives the cutoff.
    Batches of 1000 notices until none is left; each UPDATE locks only the notice rows it
    changes and reads no personal data. Idempotent: an erased notice no longer matches. The
    worker commits the run once.
    """

    def __init__(self, notices: NoticeRecipientRepository, clock: Clock = utc_now) -> None:
        self._notices = notices
        self._clock = clock

    async def execute(self) -> int:
        closed_before = recipients_erasable_closed_before(self._clock())
        erased = 0
        while True:
            batch = await self._notices.erase_recipients(closed_before, BATCH_SIZE)
            erased += batch
            if batch < BATCH_SIZE:
                return erased
