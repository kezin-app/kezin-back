import logging
from collections.abc import Sequence
from datetime import datetime, timedelta

from app.common.clock import Clock, utc_now
from app.common.contracts.text_screening import ScreenedText, ScreeningResult
from app.modules.reports.domain.interfaces.repositories import StopWordRepository
from app.modules.reports.domain.interfaces.stores import CachedStopWords, StopWordCache
from app.modules.reports.domain.rules.stop_words import compile_terms, screen_texts

logger = logging.getLogger(__name__)

# How long a process trusts its list before it asks the table whether it changed. The change
# event reloads the worker's list at once; the API process has no subscriber, so it re-checks
# the cheap fingerprint of the table at this interval.
RECHECK_AFTER = timedelta(seconds=30)


class ScreenTextsUseCase:
    """`TextScreeningService.screen` (reports.md §5.1; BRQ-04 S5 steps 1-3, A15, AC11; BRQ-01 R11).

    Loads the active terms on first use, keeps them in the process cache and re-checks the
    table's fingerprint every 30 seconds. A failed re-check or reload keeps the old list and
    logs a WARNING; the first load has nothing to fall back to and fails. One clock reading.
    """

    def __init__(
        self, repository: StopWordRepository, cache: StopWordCache, clock: Clock = utc_now
    ) -> None:
        self._repository = repository
        self._cache = cache
        self._clock = clock

    async def execute(self, texts: Sequence[ScreenedText]) -> ScreeningResult:
        now = self._clock()
        cached = self._cache.snapshot()
        if cached is None:
            cached = await self._load(now)
        elif now - cached.checked_at >= RECHECK_AFTER:
            cached = await self._recheck(cached, now)
        return screen_texts(cached.words, texts)

    async def _load(self, now: datetime) -> CachedStopWords:
        fingerprint = await self._repository.fingerprint()
        terms = await self._repository.list_active()
        cached = CachedStopWords(compile_terms(terms), fingerprint, now, now)
        self._cache.replace(cached)
        return cached

    async def _recheck(self, cached: CachedStopWords, now: datetime) -> CachedStopWords:
        try:
            fingerprint = await self._repository.fingerprint()
            if fingerprint == cached.fingerprint:
                self._cache.mark_checked(now)
                return CachedStopWords(cached.words, cached.fingerprint, cached.loaded_at, now)
            return await self._load(now)
        except Exception:
            logger.warning("reports_stop_words_recheck_failed keeping=%s", len(cached.words))
            return cached
