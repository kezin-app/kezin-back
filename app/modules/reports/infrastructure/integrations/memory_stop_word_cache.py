from datetime import datetime
from threading import Lock

from app.modules.reports.domain.interfaces.stores import CachedStopWords


class MemoryStopWordCache:
    """The stop-word list of one process, held in memory (reports.md §2.9). Safe to share
    between requests: a snapshot is replaced as a whole under a lock."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._cached: CachedStopWords | None = None

    def snapshot(self) -> CachedStopWords | None:
        with self._lock:
            return self._cached

    def replace(self, cached: CachedStopWords) -> None:
        with self._lock:
            self._cached = cached

    def mark_checked(self, at: datetime) -> None:
        with self._lock:
            if self._cached is not None:
                self._cached = CachedStopWords(
                    self._cached.words, self._cached.fingerprint, self._cached.loaded_at, at
                )

    def invalidate(self) -> None:
        with self._lock:
            self._cached = None
