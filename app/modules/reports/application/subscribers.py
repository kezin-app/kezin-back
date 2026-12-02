"""Subscribers reports declares (reports.md §6.2). The composition root builds them with their
repositories and `app/core/dependencies.py` registers them."""

import logging
from collections.abc import Awaitable, Callable
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.events_events import (
    EVENT_HIDDEN,
    EVENT_HIDDEN_VERSION,
    EVENT_PUBLISHED,
    EVENT_PUBLISHED_VERSION,
    EVENT_REVIEW_REQUESTED,
    EVENT_REVIEW_REQUESTED_VERSION,
    EVENT_UNPUBLISHED,
    EVENT_UNPUBLISHED_VERSION,
    MODERATION_ACTION_REJECTED,
    MODERATION_ACTION_REJECTED_VERSION,
)
from app.common.contracts.media import MediaAttachmentService
from app.common.contracts.users_events import USER_MERGED, USER_MERGED_VERSION
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.reports.application.mappers.event_review_event_mapper import (
    parse_action_rejected,
    parse_event_hidden,
    parse_event_published,
    parse_event_unpublished,
    parse_review_requested,
)
from app.modules.reports.application.use_cases.apply_event_action_rejected import (
    ApplyEventActionRejectedUseCase,
)
from app.modules.reports.application.use_cases.apply_event_published import (
    ApplyEventPublishedUseCase,
)
from app.modules.reports.application.use_cases.close_event_review_on_unpublish import (
    CloseEventReviewOnUnpublishUseCase,
)
from app.modules.reports.application.use_cases.open_event_review_case import (
    OpenEventReviewCaseUseCase,
)
from app.modules.reports.application.use_cases.reattribute_merged_cases import (
    ReattributeMergedCasesUseCase,
)
from app.modules.reports.application.use_cases.record_event_auto_hide import (
    RecordEventAutoHideUseCase,
)
from app.modules.reports.application.use_cases.reload_stop_words import ReloadStopWordsUseCase
from app.modules.reports.domain.events import STOP_WORD_CHANGED, STOP_WORD_CHANGED_VERSION
from app.modules.reports.domain.interfaces.repositories import (
    AutomatedDecisionRepository,
    CaseClosingRepository,
    CaseNumberRepository,
    EventReviewRepository,
    MergeRepository,
    ReportCaseRepository,
    StopWordRepository,
)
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


class _EventSubscriber(Subscriber):
    """One reaction to one consumed event of events: parse the payload, call one use case."""

    def __init__(
        self,
        *,
        name: str,
        event_name: str,
        event_version: int,
        handler: Callable[[EventEnvelope, AsyncSession], Awaitable[None]],
    ) -> None:
        self.name = name
        self.event_name = event_name
        self.event_version = event_version
        self._handler = handler

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await self._handler(event, session)


# The hide payload carries no title; the snapshot of the auto-hide shows this word.
EVENT_TITLE_FALLBACK: Final = "Event"


def event_review_subscribers(
    *,
    reviews_for: Callable[[AsyncSession], EventReviewRepository],
    closing_for: Callable[[AsyncSession], CaseClosingRepository],
    cases_for: Callable[[AsyncSession], ReportCaseRepository],
    numbers_for: Callable[[AsyncSession], CaseNumberRepository],
    decisions_for: Callable[[AsyncSession], AutomatedDecisionRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    media: MediaAttachmentService,
) -> tuple[Subscriber, ...]:
    """The five subscribers of the events epic's events (reports.md §6.2; story 10-12)."""

    async def review_requested(event: EventEnvelope, session: AsyncSession) -> None:
        await OpenEventReviewCaseUseCase(
            reviews_for(session),
            cases_for(session),
            numbers_for(session),
            media,
            outbox_for(session),
            session,
        ).execute(parse_review_requested(event.payload))

    async def published(event: EventEnvelope, session: AsyncSession) -> None:
        await ApplyEventPublishedUseCase(
            reviews_for(session),
            closing_for(session),
            cases_for(session),
            numbers_for(session),
            media,
            outbox_for(session),
            session,
        ).execute(parse_event_published(event.payload))

    async def hidden(event: EventEnvelope, session: AsyncSession) -> None:
        await RecordEventAutoHideUseCase(
            reviews_for(session),
            decisions_for(session),
            cases_for(session),
            numbers_for(session),
            media,
            outbox_for(session),
            session,
        ).execute(parse_event_hidden(event.payload), EVENT_TITLE_FALLBACK)

    async def unpublished(event: EventEnvelope, session: AsyncSession) -> None:
        await CloseEventReviewOnUnpublishUseCase(
            reviews_for(session), closing_for(session), media, outbox_for(session), session
        ).execute(parse_event_unpublished(event.payload))

    async def rejected(event: EventEnvelope, session: AsyncSession) -> None:
        await ApplyEventActionRejectedUseCase(reviews_for(session)).execute(
            parse_action_rejected(event.payload)
        )

    return (
        _EventSubscriber(
            name="reports.apply_event_review_requested",
            event_name=EVENT_REVIEW_REQUESTED,
            event_version=EVENT_REVIEW_REQUESTED_VERSION,
            handler=review_requested,
        ),
        _EventSubscriber(
            name="reports.apply_event_published",
            event_name=EVENT_PUBLISHED,
            event_version=EVENT_PUBLISHED_VERSION,
            handler=published,
        ),
        _EventSubscriber(
            name="reports.apply_event_hidden",
            event_name=EVENT_HIDDEN,
            event_version=EVENT_HIDDEN_VERSION,
            handler=hidden,
        ),
        _EventSubscriber(
            name="reports.apply_event_unpublished",
            event_name=EVENT_UNPUBLISHED,
            event_version=EVENT_UNPUBLISHED_VERSION,
            handler=unpublished,
        ),
        _EventSubscriber(
            name="reports.apply_event_moderation_rejected",
            event_name=MODERATION_ACTION_REJECTED,
            event_version=MODERATION_ACTION_REJECTED_VERSION,
            handler=rejected,
        ),
    )


def reattribute_merged_cases_subscriber(
    merges_for: Callable[[AsyncSession], MergeRepository],
) -> Subscriber:
    """`users.user.merged` -> the provisional account's cases move to the account it was merged
    into (reports.md §6.2)."""

    async def handler(event: EventEnvelope, session: AsyncSession) -> None:
        await ReattributeMergedCasesUseCase(merges_for(session)).execute(event.payload)

    return _EventSubscriber(
        name="reports.reattribute_merged_cases",
        event_name=USER_MERGED,
        event_version=USER_MERGED_VERSION,
        handler=handler,
    )
