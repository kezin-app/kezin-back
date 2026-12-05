from collections import deque
from datetime import datetime, timedelta


class MemoryBatchRateGate:
    """Rolling-window batch counter per source address, in this process's memory only.

    The address is a dictionary key and nothing else: never persisted, logged or returned. Entries
    older than the window are dropped on every call for the address and in a sweep of all
    addresses at most once per window, so memory holds only the last window's addresses. With
    several API workers the limit applies per worker (story 22-2 decision D-ANL-2-3).
    """

    def __init__(self, *, limit: int, window: timedelta) -> None:
        self._limit = limit
        self._window = window
        self._seen: dict[str, deque[datetime]] = {}
        self._last_sweep: datetime | None = None

    def admit(self, address: str, now: datetime) -> datetime | None:
        cutoff = now - self._window
        self._sweep(now, cutoff)
        moments = self._seen.setdefault(address, deque())
        while moments and moments[0] <= cutoff:
            moments.popleft()
        if len(moments) >= self._limit:
            return moments[0] + self._window
        moments.append(now)
        return None

    def _sweep(self, now: datetime, cutoff: datetime) -> None:
        if self._last_sweep is not None and now - self._last_sweep < self._window:
            return
        self._last_sweep = now
        for address in [
            key for key, moments in self._seen.items() if not moments or moments[-1] <= cutoff
        ]:
            del self._seen[address]
