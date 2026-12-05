from datetime import datetime
from typing import Protocol


class BatchRateGate(Protocol):
    """Counts ingest batches per source address in process memory (BRQ-14 R10; D-26).

    The address is a transient key only: never persisted, logged or returned.
    """

    def admit(self, address: str, now: datetime) -> datetime | None:
        """Count one batch; return None when admitted, else the moment a retry is allowed."""
        ...
