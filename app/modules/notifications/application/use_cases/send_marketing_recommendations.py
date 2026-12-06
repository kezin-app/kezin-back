import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.common.clock import Clock
from app.common.contracts.accounts import AccountReader
from app.common.contracts.consents import ConsentStatusReader
from app.common.contracts.event_facts import EventFacts, EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.notifications.application.dto import CreationPorts, NotificationDraft
from app.modules.notifications.application.operations.create_notification_operation import (
    create_notification,
)
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import NotificationTargetType, NotificationType
from app.modules.notifications.domain.interfaces.repositories import NotificationRepository
from app.modules.notifications.domain.rules.marketing import (
    CANDIDATE_LIMIT,
    MARKETING_WINDOW,
    OFFSET_ARG,
    PAGE_SIZE,
    SEND_MARKETING_RECOMMENDATIONS_JOB_NAME,
    WEEK_ARG,
    marketing_source_id,
    page_queueing_lock,
    within_cap,
)
from app.modules.notifications.domain.rules.params import EVENT_TITLE

logger = logging.getLogger(__name__)

type _AudienceKey = tuple[UUID, frozenset[UUID]]


@dataclass(slots=True)
class _EventAudience:
    title: str
    user_ids: list[UUID]


@dataclass(frozen=True, slots=True)
class MarketingPageResult:
    consenting: int
    sent: int
    has_next_page: bool


class SendMarketingRecommendationsUseCase:
    """`notifications.send_marketing_recommendations` (story 20-11; BRQ-10 S2, R3, A8, AC6,
    AC7, AC8; `notifications.md` §2 "Marketing"): one page of the weekly run.

    The audience is the users whose C5 consent is granted (`ConsentStatusReader`, users owns the
    records). The consent is read again for the page just before its rows are created, so a
    withdrawal stops the sends that follow (S2 step 4); the `users.consent.changed` reaction
    drops what was queued before. A user with 2 marketing rows in the last 7 days gets nothing
    (rolling window, AC8). The event is the soonest upcoming public event of the user's city and
    chosen categories (R3); the profile's non-personalized flag changes nothing, because the
    recommendation never uses anything else (D-NTF-11-4). Every row carries the `turn_off_marketing`
    action through the catalog. `marketing_news` is never created (Q-NOTIFICATIONS-4).

    A full page asks for the next one through the outbox. Runs in the job's transaction (the
    worker commits); a repeated run of the same week creates no second row, because the week is
    the source id."""

    def __init__(
        self,
        consents: ConsentStatusReader,
        accounts: AccountReader,
        events: EventReader,
        memberships: EventMembershipReader,
        notifications: NotificationRepository,
        ports: CreationPorts,
        outbox: EventOutbox,
        clock: Clock,
    ) -> None:
        self._consents = consents
        self._accounts = accounts
        self._events = events
        self._memberships = memberships
        self._notifications = notifications
        self._ports = ports
        self._outbox = outbox
        self._clock = clock

    async def execute(self, *, week: date, offset: int) -> MarketingPageResult:
        now = self._clock()
        page = list(await self._consents.list_marketing_consenting_user_ids(offset, PAGE_SIZE))
        has_next_page = len(page) == PAGE_SIZE
        if has_next_page:
            await self._request_next_page(week, offset + PAGE_SIZE)
        if not page:
            return MarketingPageResult(0, 0, False)
        sent = await self._send_page(page, week, now)
        logger.info(
            "notifications_marketing_page_sent week=%s offset=%d consenting=%d sent=%d",
            week,
            offset,
            len(page),
            sent,
        )
        return MarketingPageResult(len(page), sent, has_next_page)

    async def _request_next_page(self, week: date, offset: int) -> None:
        await self._outbox.request_job(
            JobRequest(
                job_name=SEND_MARKETING_RECOMMENDATIONS_JOB_NAME,
                args={WEEK_ARG: week.isoformat(), OFFSET_ARG: offset},
                queueing_lock=page_queueing_lock(week, offset),
            )
        )

    async def _send_page(self, page: Sequence[UUID], week: date, now: datetime) -> int:
        granted = await self._consents.get_marketing_consents(page)
        consenting = [user_id for user_id in page if granted.get(user_id)]
        profiles = await self._accounts.get_notification_profiles(consenting)
        counts = await self._notifications.count_marketing_since(consenting, now - MARKETING_WINDOW)
        audience: dict[UUID, _AudienceKey] = {}
        for user_id in consenting:
            profile = profiles.get(user_id)
            if profile is None or not within_cap(counts.get(user_id, 0)):
                continue
            if profile.city_id is not None and profile.category_ids:
                audience[user_id] = (profile.city_id, frozenset(profile.category_ids))
        if not audience:
            return 0
        candidates = await self._candidates(set(audience.values()), now)
        return await self._create_rows(await self._pick_events(audience, candidates), week)

    async def _candidates(
        self, keys: Iterable[_AudienceKey], now: datetime
    ) -> Mapping[_AudienceKey, Sequence[EventFacts]]:
        """The upcoming public events of each distinct (city, categories) of the page, read
        once."""
        ids_by_key = {
            key: await self._events.list_recommended_event_ids(
                key[0], sorted(key[1]), now, CANDIDATE_LIMIT
            )
            for key in keys
        }
        facts = await self._events.get_events(
            list({event_id for ids in ids_by_key.values() for event_id in ids})
        )
        return {
            key: [
                facts[event_id]
                for event_id in ids
                if event_id in facts and _is_recommendable(facts[event_id])
            ]
            for key, ids in ids_by_key.items()
        }

    async def _pick_events(
        self,
        audience: Mapping[UUID, _AudienceKey],
        candidates: Mapping[_AudienceKey, Sequence[EventFacts]],
    ) -> Mapping[UUID, _EventAudience]:
        """Users grouped by the event chosen for them: the first candidate they neither
        organize nor joined."""
        chosen: dict[UUID, _EventAudience] = {}
        for user_id, key in audience.items():
            for event in candidates[key]:
                if event.organizer_id == user_id:
                    continue
                if await self._memberships.is_joined(event.event_id, user_id):
                    continue
                chosen.setdefault(event.event_id, _EventAudience(event.title, [])).user_ids.append(
                    user_id
                )
                break
        return chosen

    async def _create_rows(self, chosen: Mapping[UUID, _EventAudience], week: date) -> int:
        sent = 0
        for event_id, event_audience in chosen.items():
            created = await create_notification(
                NotificationDraft(
                    recipient_ids=event_audience.user_ids,
                    type=NotificationType.MARKETING_RECOMMENDATION,
                    variant=None,
                    params={EVENT_TITLE: event_audience.title},
                    is_private_event=False,
                    target=NotificationTarget(type=NotificationTargetType.EVENT, event_id=event_id),
                    source_outbox_id=marketing_source_id(week),
                    event_id=event_id,
                    event_title=event_audience.title,
                ),
                **self._ports.kwargs(),
            )
            sent += len(created)
        return sent


def _is_recommendable(event: EventFacts) -> bool:
    return event.state == "published" and event.type == "public"
