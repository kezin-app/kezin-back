import asyncio
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.common.contracts.accounts import AccountReader, NotificationProfile
from app.common.contracts.consents import ConsentStatusReader
from app.common.contracts.event_facts import EventFacts, EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.notifications.application import dto
from app.modules.notifications.application.dto import CreationPorts, NotificationDraft
from app.modules.notifications.application.use_cases import send_marketing_recommendations
from app.modules.notifications.application.use_cases.send_marketing_recommendations import (
    SendMarketingRecommendationsUseCase,
)
from app.modules.notifications.domain.enums import NotificationTargetType, NotificationType
from app.modules.notifications.domain.interfaces.repositories import NotificationRepository
from app.modules.notifications.domain.rules.marketing import (
    MARKETING_WINDOW,
    PAGE_SIZE,
    marketing_source_id,
)

NOW = datetime(2026, 12, 7, 6, 0, tzinfo=UTC)
WEEK = date(2026, 12, 7)
CITY, OTHER_CITY = uuid4(), uuid4()
CATEGORY, OTHER_CATEGORY = uuid4(), uuid4()


def _profile(user_id: UUID, **changes: Any) -> NotificationProfile:
    values: dict[str, Any] = {
        "user_id": user_id,
        "status": "active",
        "language": "ru",
        "city_id": CITY,
        "category_ids": (CATEGORY,),
        "non_personalized_feed": False,
    }
    return NotificationProfile(**{**values, **changes})


def _event(title: str, *, organizer_id: UUID | None = None, **changes: Any) -> EventFacts:
    values: dict[str, Any] = {
        "event_id": uuid4(),
        "organizer_id": organizer_id or uuid4(),
        "type": "public",
        "state": "published",
        "title": title,
        "category_id": CATEGORY,
        "city_id": CITY,
        "start_at": NOW + timedelta(days=2),
        "end_at": NOW + timedelta(days=2, hours=3),
        "capacity": 10,
        "join_policy": "open",
        "restriction": None,
        "place_id": None,
        "place_name": None,
        "location_text": "Abay Ave 10",
        "location_lat": 43.2,
        "location_lng": 76.9,
        "meeting_point_text": None,
        "cover_media_id": None,
        "cancelled_at": None,
        "first_published_at": NOW - timedelta(days=2),
        "last_material_change_at": None,
        "review_round": 1,
    }
    return EventFacts(**{**values, **changes})


class _Consents:
    def __init__(self, page: Sequence[UUID], *, granted: Collection[UUID] | None = None) -> None:
        self._page = list(page)
        self._granted = set(self._page if granted is None else granted)
        self.page_args: list[tuple[int, int]] = []

    async def list_marketing_consenting_user_ids(self, offset: int, limit: int) -> Sequence[UUID]:
        self.page_args.append((offset, limit))
        return self._page

    async def get_marketing_consents(self, user_ids: Collection[UUID]) -> Mapping[UUID, bool]:
        return {user_id: user_id in self._granted for user_id in user_ids}


class _Accounts:
    def __init__(self, profiles: Mapping[UUID, NotificationProfile]) -> None:
        self._profiles = profiles

    async def get_notification_profiles(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, NotificationProfile]:
        return {
            user_id: self._profiles[user_id] for user_id in user_ids if user_id in self._profiles
        }


class _Events:
    def __init__(
        self, by_audience: Mapping[tuple[UUID, frozenset[UUID]], list[EventFacts]]
    ) -> None:
        self._by_audience = by_audience
        self.recommended_calls: list[tuple[UUID, list[UUID], datetime, int]] = []

    async def list_recommended_event_ids(
        self, city_id: UUID, category_ids: Sequence[UUID], starting_after: datetime, limit: int
    ) -> Sequence[UUID]:
        self.recommended_calls.append((city_id, list(category_ids), starting_after, limit))
        return [
            event.event_id
            for event in self._by_audience.get((city_id, frozenset(category_ids)), [])
        ]

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        known = {e.event_id: e for events in self._by_audience.values() for e in events}
        return {event_id: known[event_id] for event_id in event_ids if event_id in known}


class _Memberships:
    def __init__(self, joined: Collection[tuple[UUID, UUID]] = ()) -> None:
        self._joined = set(joined)

    async def is_joined(self, event_id: UUID, user_id: UUID) -> bool:
        return (event_id, user_id) in self._joined


class _Notifications:
    def __init__(self, counts: Mapping[UUID, int] | None = None) -> None:
        self._counts = counts or {}
        self.since: list[datetime] = []

    async def count_marketing_since(
        self, user_ids: Collection[UUID], since: datetime
    ) -> Mapping[UUID, int]:
        self.since.append(since)
        return {u: self._counts[u] for u in user_ids if u in self._counts}


class _Outbox:
    def __init__(self) -> None:
        self.jobs: list[JobRequest] = []

    async def request_job(self, request: JobRequest) -> UUID:
        self.jobs.append(request)
        return uuid4()


class _Ports:
    def kwargs(self) -> dto.CreationKwargs:
        return cast(dto.CreationKwargs, {})


class _Pipeline:
    def __init__(self) -> None:
        self.drafts: list[NotificationDraft] = []

    async def __call__(self, draft: NotificationDraft, **_: Any) -> list[UUID]:
        self.drafts.append(draft)
        return list(draft.recipient_ids)


def _run(
    monkeypatch: pytest.MonkeyPatch,
    *,
    consents: _Consents,
    profiles: Mapping[UUID, NotificationProfile],
    events: _Events,
    memberships: _Memberships | None = None,
    notifications: _Notifications | None = None,
    offset: int = 0,
) -> tuple[_Pipeline, _Outbox, Any]:
    pipeline, outbox = _Pipeline(), _Outbox()
    monkeypatch.setattr(send_marketing_recommendations, "create_notification", pipeline)
    result = asyncio.run(
        SendMarketingRecommendationsUseCase(
            cast(ConsentStatusReader, consents),
            cast(AccountReader, _Accounts(profiles)),
            cast(EventReader, events),
            cast(EventMembershipReader, memberships or _Memberships()),
            cast(NotificationRepository, notifications or _Notifications()),
            cast(CreationPorts, _Ports()),
            cast(EventOutbox, outbox),
            lambda: NOW,
        ).execute(week=WEEK, offset=offset)
    )
    return pipeline, outbox, result


def test_users_with_the_same_event_get_one_draft_of_the_recommendation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second = uuid4(), uuid4()
    event = _event("Board games")
    events = _Events({(CITY, frozenset({CATEGORY})): [event]})

    pipeline, outbox, result = _run(
        monkeypatch,
        consents=_Consents([first, second]),
        profiles={first: _profile(first), second: _profile(second)},
        events=events,
    )

    [draft] = pipeline.drafts
    assert draft.type is NotificationType.MARKETING_RECOMMENDATION
    assert draft.variant is None
    assert list(draft.recipient_ids) == [first, second]
    assert dict(draft.params) == {"event_title": "Board games"}
    assert draft.target.type is NotificationTargetType.EVENT
    assert draft.target.event_id == event.event_id == draft.event_id
    assert draft.source_outbox_id == marketing_source_id(WEEK)
    assert draft.author_id is None and draft.is_private_event is False
    assert (result.consenting, result.sent, result.has_next_page) == (2, 2, False)
    assert outbox.jobs == []
    assert len(events.recommended_calls) == 1  # one read for the one (city, categories)


def test_a_consent_withdrawn_since_the_listing_gets_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kept, withdrawn = uuid4(), uuid4()
    events = _Events({(CITY, frozenset({CATEGORY})): [_event("Board games")]})

    pipeline, _, _ = _run(
        monkeypatch,
        consents=_Consents([kept, withdrawn], granted=[kept]),
        profiles={kept: _profile(kept), withdrawn: _profile(withdrawn)},
        events=events,
    )

    [draft] = pipeline.drafts
    assert list(draft.recipient_ids) == [kept]


def test_a_user_with_two_marketing_rows_in_the_window_is_skipped_and_one_row_still_counts_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capped, one_left, fresh = uuid4(), uuid4(), uuid4()
    notifications = _Notifications({capped: 2, one_left: 1})
    events = _Events({(CITY, frozenset({CATEGORY})): [_event("Board games")]})

    pipeline, _, _ = _run(
        monkeypatch,
        consents=_Consents([capped, one_left, fresh]),
        profiles={u: _profile(u) for u in (capped, one_left, fresh)},
        events=events,
        notifications=notifications,
    )

    [draft] = pipeline.drafts
    assert list(draft.recipient_ids) == [one_left, fresh]
    assert notifications.since == [NOW - MARKETING_WINDOW]


def test_a_user_without_a_city_or_categories_or_a_profile_gets_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    no_city, no_categories, no_profile = uuid4(), uuid4(), uuid4()
    events = _Events({(CITY, frozenset({CATEGORY})): [_event("Board games")]})

    pipeline, _, result = _run(
        monkeypatch,
        consents=_Consents([no_city, no_categories, no_profile]),
        profiles={
            no_city: _profile(no_city, city_id=None),
            no_categories: _profile(no_categories, category_ids=()),
        },
        events=events,
    )

    assert pipeline.drafts == []
    assert result.sent == 0 and events.recommended_calls == []


def test_the_feed_rule_asks_for_the_users_city_and_categories_only_either_way(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plain, off = uuid4(), uuid4()
    events = _Events(
        {
            (CITY, frozenset({CATEGORY})): [_event("Board games")],
            (OTHER_CITY, frozenset({CATEGORY, OTHER_CATEGORY})): [_event("Hiking")],
        }
    )

    pipeline, _, _ = _run(
        monkeypatch,
        consents=_Consents([plain, off]),
        profiles={
            plain: _profile(plain),
            off: _profile(
                off,
                city_id=OTHER_CITY,
                category_ids=(CATEGORY, OTHER_CATEGORY),
                non_personalized_feed=True,
            ),
        },
        events=events,
    )

    assert {(city, tuple(sorted(cats))) for city, cats, _, _ in events.recommended_calls} == {
        (CITY, (CATEGORY,)),
        (OTHER_CITY, tuple(sorted((CATEGORY, OTHER_CATEGORY)))),
    }
    assert all(start == NOW for _, _, start, _ in events.recommended_calls)
    assert sorted(dict(d.params)["event_title"] for d in pipeline.drafts) == [
        "Board games",
        "Hiking",
    ]


def test_events_the_user_organizes_or_joined_and_events_not_public_published_are_passed_over(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = uuid4()
    own = _event("Own", organizer_id=user)
    joined = _event("Joined")
    hidden = _event("Hidden", state="hidden")
    private = _event("Private", type="private")
    fine = _event("Fine")
    events = _Events({(CITY, frozenset({CATEGORY})): [own, joined, hidden, private, fine]})

    pipeline, _, _ = _run(
        monkeypatch,
        consents=_Consents([user]),
        profiles={user: _profile(user)},
        events=events,
        memberships=_Memberships([(joined.event_id, user)]),
    )

    [draft] = pipeline.drafts
    assert dict(draft.params) == {"event_title": "Fine"}


def test_no_candidate_event_means_no_draft(monkeypatch: pytest.MonkeyPatch) -> None:
    user = uuid4()

    pipeline, _, result = _run(
        monkeypatch,
        consents=_Consents([user]),
        profiles={user: _profile(user)},
        events=_Events({}),
    )

    assert pipeline.drafts == [] and result.sent == 0


def test_a_full_page_requests_the_next_one_of_the_same_week(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = [uuid4() for _ in range(PAGE_SIZE)]
    consents = _Consents(page)

    _, outbox, result = _run(
        monkeypatch,
        consents=consents,
        profiles={},
        events=_Events({}),
        offset=PAGE_SIZE,
    )

    assert consents.page_args == [(PAGE_SIZE, PAGE_SIZE)]
    assert result.has_next_page is True
    [request] = outbox.jobs
    assert request.job_name == "notifications.send_marketing_recommendations"
    assert request.args == {"week": "2026-12-07", "offset": 2 * PAGE_SIZE}
    assert request.queueing_lock is not None and request.queueing_lock.endswith(
        f":2026-12-07:{2 * PAGE_SIZE}"
    )


def test_an_empty_page_ends_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    pipeline, outbox, result = _run(
        monkeypatch, consents=_Consents([]), profiles={}, events=_Events({})
    )

    assert pipeline.drafts == [] and outbox.jobs == []
    assert (result.consenting, result.sent, result.has_next_page) == (0, 0, False)
