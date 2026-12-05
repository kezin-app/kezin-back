"""`EraseNoticeRecipientsUseCase`: the cutoff is 12 months before the single clock reading, and
the run repeats full batches until a short one (story 23-7; D-27, SPEC DEC-I1)."""

import asyncio
from datetime import UTC, datetime

from app.modules.incidents.application.use_cases.erase_notice_recipients import (
    BATCH_SIZE,
    EraseNoticeRecipientsUseCase,
)

NOW = datetime(2026, 12, 5, 22, 45, tzinfo=UTC)


class FakeNotices:
    def __init__(self, pending: int) -> None:
        self.pending = pending
        self.calls: list[tuple[datetime, int]] = []

    async def erase_recipients(self, closed_before: datetime, limit: int) -> int:
        self.calls.append((closed_before, limit))
        erased = min(self.pending, limit)
        self.pending -= erased
        return erased


def test_the_run_erases_in_batches_until_none_is_left() -> None:
    notices = FakeNotices(pending=2 * BATCH_SIZE + 3)
    reads: list[datetime] = []

    def clock() -> datetime:
        reads.append(NOW)
        return NOW

    erased = asyncio.run(EraseNoticeRecipientsUseCase(notices, clock).execute())

    cutoff = datetime(2025, 12, 5, 22, 45, tzinfo=UTC)
    assert erased == 2 * BATCH_SIZE + 3
    assert notices.calls == [(cutoff, BATCH_SIZE)] * 3
    assert len(reads) == 1


def test_a_run_with_nothing_to_erase_stops_after_one_batch() -> None:
    notices = FakeNotices(pending=0)

    assert asyncio.run(EraseNoticeRecipientsUseCase(notices, lambda: NOW).execute()) == 0
    assert len(notices.calls) == 1
