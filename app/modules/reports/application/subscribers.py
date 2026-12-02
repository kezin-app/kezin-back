"""Subscribers reports declares (reports.md §6.2). The composition root builds them with their
repositories and `app/core/dependencies.py` registers them."""

import logging
from collections.abc import Callable
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.reports.application.use_cases.reload_stop_words import ReloadStopWordsUseCase
from app.modules.reports.domain.events import STOP_WORD_CHANGED, STOP_WORD_CHANGED_VERSION
from app.modules.reports.domain.interfaces.repositories import StopWordRepository
from app.modules.reports.domain.interfaces.stores import StopWordCache

logger = logging.getLogger(__name__)

RELOAD_STOP_WORDS_SUBSCRIBER: Final = "reports.reload_stop_words"


class _ReloadStopWordsSubscriber(Subscriber):
    """`reports.stop_word.changed` -> reload the screening list of this process."""

    name = RELOAD_STOP_WORDS_SUBSCRIBER
    event_name = STOP_WORD_CHANGED
    event_version = STOP_WORD_CHANGED_VERSION

    def __init__(
        self, words_for: Callable[[AsyncSession], StopWordRepository], cache: StopWordCache
    ) -> None:
        self._words_for = words_for
        self._cache = cache

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        reloaded = await ReloadStopWordsUseCase(self._words_for(session), self._cache).execute()
        logger.info(
            "reports_stop_words_reloaded outbox_id=%s reloaded=%s", event.outbox_id, reloaded
        )


def reload_stop_words_subscriber(
    words_for: Callable[[AsyncSession], StopWordRepository], cache: StopWordCache
) -> Subscriber:
    return _ReloadStopWordsSubscriber(words_for, cache)
