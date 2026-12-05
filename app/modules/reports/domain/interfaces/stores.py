from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.modules.reports.domain.entities import StopWordFingerprint
from app.modules.reports.domain.rules.stop_words import CompiledStopWord


@dataclass(frozen=True)
class CachedStopWords:
    words: tuple[CompiledStopWord, ...]
    fingerprint: StopWordFingerprint
    loaded_at: datetime
    checked_at: datetime


class StopWordCache(Protocol):
    """The active stop-word list kept in the memory of one process (reports.md §2.9)."""

    def snapshot(self) -> CachedStopWords | None: ...

    def replace(self, cached: CachedStopWords) -> None: ...

    def mark_checked(self, at: datetime) -> None: ...

    def invalidate(self) -> None: ...
