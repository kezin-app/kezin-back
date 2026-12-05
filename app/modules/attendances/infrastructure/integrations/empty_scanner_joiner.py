"""INTERIM (epic 17): stands in for participations `ScannerJoinService` until the participations
epic.

It is unreachable in production while `EmptyEventReader` returns no event, so a scan never gets
past the event lookup; tests bind a double. Epic 15 rebinds the port and deletes this file.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.scanner_join import ScannerJoinCheck


class EmptyScannerJoiner:
    """INTERIM (epic 17): stands in for participations `ScannerJoinService` until the
    participations epic."""

    async def check(self, event_id: UUID, user_id: UUID) -> ScannerJoinCheck:
        raise NotImplementedError("ScannerJoinService is built by the participations epic (15)")

    async def join_and_confirm(self, session: AsyncSession, event_id: UUID, user_id: UUID) -> UUID:
        raise NotImplementedError("ScannerJoinService is built by the participations epic (15)")
