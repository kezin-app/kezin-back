from datetime import datetime
from typing import Protocol


class CaseNumberRepository(Protocol):
    async def allocate(self, created_at: datetime) -> str:
        """Next `KZ-<year>-<6 digits>` in the caller's transaction (one statement, row-locked)."""
        ...
