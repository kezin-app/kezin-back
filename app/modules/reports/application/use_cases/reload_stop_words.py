import logging

from app.common.clock import Clock, utc_now
from app.modules.reports.domain.interfaces.repositories import StopWordRepository
from app.modules.reports.domain.interfaces.stores import CachedStopWords, StopWordCache
from app.modules.reports.domain.rules.stop_words import compile_terms

logger = logging.getLogger(__name__)


class ReloadStopWordsUseCase:
    """`reports.reload_stop_words`: reload the process list after `reports.stop_word.changed`
    (reports.md §6.1). A failed reload keeps the old list and logs a WARNING (reports-design.md
    "Stop words and screening"); a process restart reloads from the database."""

    def __init__(
        self, repository: StopWordRepository, cache: StopWordCache, clock: Clock = utc_now
    ) -> None:
        self._repository = repository
        self._cache = cache
        self._clock = clock

    async def execute(self) -> bool:
        now = self._clock()
        try:
            fingerprint = await self._repository.fingerprint()
            terms = await self._repository.list_active()
        except Exception:
            logger.warning("reports_stop_words_reload_failed")
            return False
        self._cache.replace(CachedStopWords(compile_terms(terms), fingerprint, now, now))
        return True
