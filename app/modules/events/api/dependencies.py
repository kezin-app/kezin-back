from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, Header, Path, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.contracts.app_config import AppConfigReader
from app.common.contracts.attendance_records import AttendanceRecordReader
from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.eligibility import OrganizerEligibilityReader
from app.common.contracts.event_join_rights import EventJoinRightReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.feed_preferences import FeedPreferencesReader
from app.common.contracts.media import MediaAttachmentService, MediaReader
from app.common.contracts.moderation_restrictions import ModerationRestrictionReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.contracts.people import PersonReader
from app.common.contracts.place_catalog import PlaceCatalogReader
from app.common.contracts.text_screening import TextScreeningService
from app.common.events.outbox import EventOutbox
from app.common.pagination.schemas import SortingMethod
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_admin_audit_context,
    get_app_config_reader,
    get_attendance_record_reader,
    get_attendance_stats_reader,
    get_block_reader,
    get_catalog_reader,
    get_event_join_right_reader,
    get_event_membership_reader,
    get_event_outbox,
    get_feed_preferences_reader,
    get_media_attachment_service,
    get_media_reader,
    get_moderation_restriction_reader,
    get_organizer_eligibility_reader,
    get_organizer_event_stats_reader,
    get_participation_terms_service,
    get_person_reader,
    get_place_catalog_reader,
    get_text_screening_service,
)
from app.core.security import guest_rate_limit
from app.modules.events.api.schemas import EventFeedMode, SpokenLanguage
from app.modules.events.application.dto import (
    EventViewReaders,
    FeedQueryDto,
    PlaceEventsQueryDto,
    SavedListQueryDto,
)
from app.modules.events.application.use_cases.cancel_event import CancelEventUseCase
from app.modules.events.application.use_cases.count_feed import CountFeedUseCase
from app.modules.events.application.use_cases.create_event import CreateEventUseCase
from app.modules.events.application.use_cases.delete_event import DeleteEventUseCase
from app.modules.events.application.use_cases.get_admin_event import GetAdminEventUseCase
from app.modules.events.application.use_cases.get_event import GetEventUseCase
from app.modules.events.application.use_cases.list_admin_events import ListAdminEventsUseCase
from app.modules.events.application.use_cases.list_feed import ListFeedUseCase
from app.modules.events.application.use_cases.list_place_events import ListPlaceEventsUseCase
from app.modules.events.application.use_cases.list_saved_events import ListSavedEventsUseCase
from app.modules.events.application.use_cases.publish_event import PublishEventUseCase
from app.modules.events.application.use_cases.save_event import SaveEventUseCase
from app.modules.events.application.use_cases.search_events import SearchEventsUseCase
from app.modules.events.application.use_cases.unsave_event import UnsaveEventUseCase
from app.modules.events.application.use_cases.update_event import UpdateEventUseCase
from app.modules.events.domain.enums import EventLanguage, FeedMode
from app.modules.events.infrastructure.persistence.sqlalchemy_event_lifecycle_repository import (
    SqlAlchemyEventLifecycleRepository,
)
from app.modules.events.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyEventRepository,
)

_guest_rate_limit = guest_rate_limit()


async def limit_guest_requests(request: Request) -> None:
    """The guest rate limit (BRQ-03 A7, BRQ-12 R10); a request with a token is not a guest."""
    if request.headers.get("Authorization") is None:
        await _guest_rate_limit(request)


GuestRateLimitDep = Depends(limit_guest_requests)


def get_event_use_case(
    session: AsyncSession = Depends(get_db),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    join_rights: EventJoinRightReader = Depends(get_event_join_right_reader),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    places: PlaceCatalogReader = Depends(get_place_catalog_reader),
    media: MediaReader = Depends(get_media_reader),
    persons: PersonReader = Depends(get_person_reader),
    event_stats: OrganizerEventStatsReader = Depends(get_organizer_event_stats_reader),
    attendance_stats: AttendanceStatsReader = Depends(get_attendance_stats_reader),
) -> GetEventUseCase:
    return GetEventUseCase(
        events=SqlAlchemyEventRepository(session),
        membership=membership,
        blocks=blocks,
        join_rights=join_rights,
        catalogs=catalogs,
        places=places,
        media=media,
        persons=persons,
        event_stats=event_stats,
        attendance_stats=attendance_stats,
    )


GetEventUseCaseDep = Annotated[GetEventUseCase, Depends(get_event_use_case)]


def get_list_feed_use_case(
    session: AsyncSession = Depends(get_db),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    preferences: FeedPreferencesReader = Depends(get_feed_preferences_reader),
    places: PlaceCatalogReader = Depends(get_place_catalog_reader),
    media: MediaReader = Depends(get_media_reader),
    persons: PersonReader = Depends(get_person_reader),
    event_stats: OrganizerEventStatsReader = Depends(get_organizer_event_stats_reader),
    attendance_stats: AttendanceStatsReader = Depends(get_attendance_stats_reader),
) -> ListFeedUseCase:
    return ListFeedUseCase(
        events=SqlAlchemyEventRepository(session),
        membership=membership,
        blocks=blocks,
        catalogs=catalogs,
        preferences=preferences,
        places=places,
        media=media,
        persons=persons,
        event_stats=event_stats,
        attendance_stats=attendance_stats,
    )


def get_search_events_use_case(
    session: AsyncSession = Depends(get_db),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    preferences: FeedPreferencesReader = Depends(get_feed_preferences_reader),
    places: PlaceCatalogReader = Depends(get_place_catalog_reader),
    media: MediaReader = Depends(get_media_reader),
    persons: PersonReader = Depends(get_person_reader),
    event_stats: OrganizerEventStatsReader = Depends(get_organizer_event_stats_reader),
    attendance_stats: AttendanceStatsReader = Depends(get_attendance_stats_reader),
) -> SearchEventsUseCase:
    return SearchEventsUseCase(
        events=SqlAlchemyEventRepository(session),
        membership=membership,
        blocks=blocks,
        catalogs=catalogs,
        preferences=preferences,
        places=places,
        media=media,
        persons=persons,
        event_stats=event_stats,
        attendance_stats=attendance_stats,
    )


def get_save_event_use_case(
    session: AsyncSession = Depends(get_db),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    join_rights: EventJoinRightReader = Depends(get_event_join_right_reader),
) -> SaveEventUseCase:
    return SaveEventUseCase(
        events=SqlAlchemyEventRepository(session),
        membership=membership,
        blocks=blocks,
        join_rights=join_rights,
        unit_of_work=SqlAlchemyUnitOfWork(session),
    )


def get_unsave_event_use_case(session: AsyncSession = Depends(get_db)) -> UnsaveEventUseCase:
    return UnsaveEventUseCase(
        events=SqlAlchemyEventRepository(session), unit_of_work=SqlAlchemyUnitOfWork(session)
    )


def get_list_saved_events_use_case(
    session: AsyncSession = Depends(get_db),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    places: PlaceCatalogReader = Depends(get_place_catalog_reader),
    media: MediaReader = Depends(get_media_reader),
    persons: PersonReader = Depends(get_person_reader),
    event_stats: OrganizerEventStatsReader = Depends(get_organizer_event_stats_reader),
    attendance_stats: AttendanceStatsReader = Depends(get_attendance_stats_reader),
) -> ListSavedEventsUseCase:
    return ListSavedEventsUseCase(
        events=SqlAlchemyEventRepository(session),
        membership=membership,
        blocks=blocks,
        catalogs=catalogs,
        places=places,
        media=media,
        persons=persons,
        event_stats=event_stats,
        attendance_stats=attendance_stats,
    )


def get_list_place_events_use_case(
    session: AsyncSession = Depends(get_db),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    places: PlaceCatalogReader = Depends(get_place_catalog_reader),
    media: MediaReader = Depends(get_media_reader),
    persons: PersonReader = Depends(get_person_reader),
    event_stats: OrganizerEventStatsReader = Depends(get_organizer_event_stats_reader),
    attendance_stats: AttendanceStatsReader = Depends(get_attendance_stats_reader),
) -> ListPlaceEventsUseCase:
    return ListPlaceEventsUseCase(
        events=SqlAlchemyEventRepository(session),
        membership=membership,
        blocks=blocks,
        catalogs=catalogs,
        places=places,
        media=media,
        persons=persons,
        event_stats=event_stats,
        attendance_stats=attendance_stats,
    )


def get_count_feed_use_case(
    session: AsyncSession = Depends(get_db),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    preferences: FeedPreferencesReader = Depends(get_feed_preferences_reader),
) -> CountFeedUseCase:
    return CountFeedUseCase(
        events=SqlAlchemyEventRepository(session),
        membership=membership,
        blocks=blocks,
        catalogs=catalogs,
        preferences=preferences,
    )


ListFeedUseCaseDep = Annotated[ListFeedUseCase, Depends(get_list_feed_use_case)]
CountFeedUseCaseDep = Annotated[CountFeedUseCase, Depends(get_count_feed_use_case)]
SaveEventUseCaseDep = Annotated[SaveEventUseCase, Depends(get_save_event_use_case)]
UnsaveEventUseCaseDep = Annotated[UnsaveEventUseCase, Depends(get_unsave_event_use_case)]
ListSavedEventsUseCaseDep = Annotated[
    ListSavedEventsUseCase, Depends(get_list_saved_events_use_case)
]
ListPlaceEventsUseCaseDep = Annotated[
    ListPlaceEventsUseCase, Depends(get_list_place_events_use_case)
]
SearchEventsUseCaseDep = Annotated[SearchEventsUseCase, Depends(get_search_events_use_case)]

APP_PAGE_SIZE_MAX = 20
WEB_PAGE_SIZE_MAX = 50
NEAR_DECIMALS = 2

CityIdQuery = Annotated[
    UUID | None, Query(description="City. Default: the profile city, then Almaty.")
]
DistrictIdQuery = Annotated[
    UUID | None,
    Query(
        description=(
            "A ranking input in the personalized feed, a filter in `mode=non_personalized`, "
            "on search and on count."
        )
    ),
]
CategoryIdsQuery = Annotated[
    list[UUID],
    Query(
        max_length=50,
        description='Filter "Interests": only these categories.',
    ),
]
DateFromQuery = Annotated[
    date | None, Query(description="Filter: start date from (Asia/Almaty, inclusive).")
]
DateToQuery = Annotated[
    date | None, Query(description="Filter: start date to (Asia/Almaty, inclusive).")
]
LanguagesQuery = Annotated[
    list[SpokenLanguage],
    Query(max_length=4, description="Filter: event language."),
]
HasFreeSeatsQuery = Annotated[bool, Query(description="Filter: hide full events (BRQ-03 AC5).")]
SortKeyQuery = Annotated[
    str,
    Query(
        min_length=1,
        description=(
            "Column to sort by; each operation lists its allowed values. "
            "Invalid → INVALID_SORT_KEY (422)."
        ),
    ),
]


def _round_near(value: float | None) -> float | None:
    """Device coordinates are rounded to 2 decimals before any use (BRQ-03 R8, BRQ-14 R8)."""
    return None if value is None else round(value, NEAR_DECIMALS)


def _page_limit(limit: int, platform: str | None) -> int:
    return min(limit, WEB_PAGE_SIZE_MAX if platform == "web" else APP_PAGE_SIZE_MAX)


def _languages(values: list[SpokenLanguage]) -> tuple[EventLanguage, ...]:
    return tuple(dict.fromkeys(EventLanguage(value.value) for value in values))


def get_feed_query(
    client_platform: Annotated[
        Literal["ios", "android", "web"] | None, Header(alias="X-Client-Platform")
    ] = None,
    page_number: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    sorting_method: Annotated[SortingMethod, Query()] = SortingMethod.DESC,
    sort_key: SortKeyQuery = "relevance",
    city_id: CityIdQuery = None,
    district_id: DistrictIdQuery = None,
    near_lat: Annotated[
        float | None,
        Query(
            ge=-90,
            le=90,
            description="Approximate latitude, rounded to 2 decimals, never stored or logged.",
        ),
    ] = None,
    near_lng: Annotated[
        float | None, Query(ge=-180, le=180, description="Approximate longitude.")
    ] = None,
    mode: Annotated[
        EventFeedMode | None, Query(description="Guests only (device setting).")
    ] = None,
    ranking_interest_ids: Annotated[
        list[UUID],
        Query(max_length=50, description="Guests only: device interests."),
    ] = [],  # noqa: B006
    category_ids: CategoryIdsQuery = [],  # noqa: B006
    date_from: DateFromQuery = None,
    date_to: DateToQuery = None,
    languages: LanguagesQuery = [],  # noqa: B006
    has_free_seats: HasFreeSeatsQuery = False,
) -> FeedQueryDto:
    """The query of `events_list_feed`; `sorting_method` is accepted and ignored (the order is
    fixed by the contract)."""
    return FeedQueryDto(
        page_number=page_number,
        limit=_page_limit(limit, client_platform),
        sort_key=sort_key,
        city_id=city_id,
        district_id=district_id,
        near_lat=_round_near(near_lat),
        near_lng=_round_near(near_lng),
        mode=FeedMode(mode.value) if mode is not None else None,
        ranking_interest_ids=tuple(dict.fromkeys(ranking_interest_ids)),
        category_ids=tuple(dict.fromkeys(category_ids)),
        date_from=date_from,
        date_to=date_to,
        languages=_languages(languages),
        has_free_seats=has_free_seats,
        query=None,
    )


def get_search_query(
    q: Annotated[
        str,
        Query(
            max_length=100,
            description="At least 2 characters.",
            json_schema_extra={"minLength": 2},
        ),
    ],
    client_platform: Annotated[
        Literal["ios", "android", "web"] | None, Header(alias="X-Client-Platform")
    ] = None,
    page_number: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    sorting_method: Annotated[SortingMethod, Query()] = SortingMethod.DESC,
    sort_key: SortKeyQuery = "relevance",
    city_id: CityIdQuery = None,
    district_id: DistrictIdQuery = None,
    near_lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    near_lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
    category_ids: CategoryIdsQuery = [],  # noqa: B006
    date_from: DateFromQuery = None,
    date_to: DateToQuery = None,
    languages: LanguagesQuery = [],  # noqa: B006
    has_free_seats: HasFreeSeatsQuery = False,
) -> FeedQueryDto:
    """The query of `events_search_events`. The text is checked in the use case, so a too short
    text answers SEARCH_QUERY_TOO_SHORT; `sorting_method` is accepted and ignored; the near point
    is accepted for parity with the feed and does not change the fixed search order."""
    return FeedQueryDto(
        page_number=page_number,
        limit=_page_limit(limit, client_platform),
        sort_key=sort_key,
        city_id=city_id,
        district_id=district_id,
        near_lat=None,
        near_lng=None,
        mode=None,
        ranking_interest_ids=(),
        category_ids=tuple(dict.fromkeys(category_ids)),
        date_from=date_from,
        date_to=date_to,
        languages=_languages(languages),
        has_free_seats=has_free_seats,
        query=q,
    )


def get_saved_list_query(
    page_number: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    sorting_method: Annotated[SortingMethod, Query()] = SortingMethod.DESC,
    sort_key: Annotated[
        str,
        Query(
            min_length=1,
            description=(
                "Column to sort by: `start_at` (default) or `created_at` (save time). "
                "Invalid → INVALID_SORT_KEY (422)."
            ),
        ),
    ] = "start_at",
) -> SavedListQueryDto:
    """The query of `events_list_saved_events`."""
    return SavedListQueryDto(
        page_number=page_number,
        limit=limit,
        sort_key=sort_key,
        descending=sorting_method is SortingMethod.DESC,
    )


def get_place_events_query(
    place_id: Annotated[UUID, Path(description="Place id.")],
    page_number: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    sorting_method: Annotated[SortingMethod, Query()] = SortingMethod.DESC,
    sort_key: Annotated[str, Query(min_length=1)] = "start_at",
) -> PlaceEventsQueryDto:
    """The query of `events_list_place_events`; `sorting_method` and `sort_key` are accepted and
    ignored (the order is fixed by the contract)."""
    return PlaceEventsQueryDto(place_id=place_id, page_number=page_number, limit=limit)


def get_feed_count_query(
    city_id: CityIdQuery = None,
    district_id: DistrictIdQuery = None,
    category_ids: CategoryIdsQuery = [],  # noqa: B006
    date_from: DateFromQuery = None,
    date_to: DateToQuery = None,
    languages: LanguagesQuery = [],  # noqa: B006
    has_free_seats: HasFreeSeatsQuery = False,
    q: Annotated[
        str | None,
        Query(min_length=2, max_length=100, description="Optional search text, as in search."),
    ] = None,
) -> FeedQueryDto:
    """The query of `events_count_feed`."""
    return FeedQueryDto(
        page_number=1,
        limit=1,
        sort_key=None,
        city_id=city_id,
        district_id=district_id,
        near_lat=None,
        near_lng=None,
        mode=None,
        ranking_interest_ids=(),
        category_ids=tuple(dict.fromkeys(category_ids)),
        date_from=date_from,
        date_to=date_to,
        languages=_languages(languages),
        has_free_seats=has_free_seats,
        query=q.strip() or None if q is not None else None,
    )


FeedQueryDep = Annotated[FeedQueryDto, Depends(get_feed_query)]
SavedListQueryDep = Annotated[SavedListQueryDto, Depends(get_saved_list_query)]
PlaceEventsQueryDep = Annotated[PlaceEventsQueryDto, Depends(get_place_events_query)]
SearchQueryDep = Annotated[FeedQueryDto, Depends(get_search_query)]
FeedCountQueryDep = Annotated[FeedQueryDto, Depends(get_feed_count_query)]


def event_view_readers(
    catalogs: CatalogReader = Depends(get_catalog_reader),
    places: PlaceCatalogReader = Depends(get_place_catalog_reader),
    media: MediaReader = Depends(get_media_reader),
    people: PersonReader = Depends(get_person_reader),
    organizer_stats: OrganizerEventStatsReader = Depends(get_organizer_event_stats_reader),
    attendance_stats: AttendanceStatsReader = Depends(get_attendance_stats_reader),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
) -> EventViewReaders:
    return EventViewReaders(
        catalogs=catalogs,
        places=places,
        media=media,
        people=people,
        organizer_stats=organizer_stats,
        attendance_stats=attendance_stats,
        membership=membership,
    )


EventViewReadersDep = Annotated[EventViewReaders, Depends(event_view_readers)]


def create_event_use_case(
    session: AsyncSession = Depends(get_db),
    readers: EventViewReaders = Depends(event_view_readers),
    get_event: GetEventUseCase = Depends(get_event_use_case),
    eligibility: OrganizerEligibilityReader = Depends(get_organizer_eligibility_reader),
    restrictions: ModerationRestrictionReader = Depends(get_moderation_restriction_reader),
    screening: TextScreeningService = Depends(get_text_screening_service),
    app_config: AppConfigReader = Depends(get_app_config_reader),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    terms: ParticipationTermsService = Depends(get_participation_terms_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> CreateEventUseCase:
    return CreateEventUseCase(
        SqlAlchemyEventLifecycleRepository(session),
        readers,
        get_event,
        eligibility,
        restrictions,
        screening,
        app_config,
        media,
        terms,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


CreateEventUseCaseDep = Annotated[CreateEventUseCase, Depends(create_event_use_case)]


def publish_event_use_case(
    session: AsyncSession = Depends(get_db),
    readers: EventViewReaders = Depends(event_view_readers),
    get_event: GetEventUseCase = Depends(get_event_use_case),
    eligibility: OrganizerEligibilityReader = Depends(get_organizer_eligibility_reader),
    restrictions: ModerationRestrictionReader = Depends(get_moderation_restriction_reader),
    screening: TextScreeningService = Depends(get_text_screening_service),
    app_config: AppConfigReader = Depends(get_app_config_reader),
    terms: ParticipationTermsService = Depends(get_participation_terms_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> PublishEventUseCase:
    return PublishEventUseCase(
        SqlAlchemyEventLifecycleRepository(session),
        readers,
        get_event,
        eligibility,
        restrictions,
        screening,
        app_config,
        terms,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def delete_event_use_case(
    session: AsyncSession = Depends(get_db),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> DeleteEventUseCase:
    return DeleteEventUseCase(
        SqlAlchemyEventLifecycleRepository(session),
        media,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


PublishEventUseCaseDep = Annotated[PublishEventUseCase, Depends(publish_event_use_case)]
DeleteEventUseCaseDep = Annotated[DeleteEventUseCase, Depends(delete_event_use_case)]


def update_event_use_case(
    session: AsyncSession = Depends(get_db),
    readers: EventViewReaders = Depends(event_view_readers),
    get_event: GetEventUseCase = Depends(get_event_use_case),
    screening: TextScreeningService = Depends(get_text_screening_service),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    terms: ParticipationTermsService = Depends(get_participation_terms_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> UpdateEventUseCase:
    return UpdateEventUseCase(
        SqlAlchemyEventLifecycleRepository(session),
        readers,
        get_event,
        screening,
        media,
        terms,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


UpdateEventUseCaseDep = Annotated[UpdateEventUseCase, Depends(update_event_use_case)]


def cancel_event_use_case(
    session: AsyncSession = Depends(get_db),
    readers: EventViewReaders = Depends(event_view_readers),
    get_event: GetEventUseCase = Depends(get_event_use_case),
    terms: ParticipationTermsService = Depends(get_participation_terms_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> CancelEventUseCase:
    return CancelEventUseCase(
        SqlAlchemyEventLifecycleRepository(session),
        readers,
        get_event,
        terms,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


CancelEventUseCaseDep = Annotated[CancelEventUseCase, Depends(cancel_event_use_case)]


def list_admin_events_use_case(
    session: AsyncSession = Depends(get_db),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    persons: PersonReader = Depends(get_person_reader),
) -> ListAdminEventsUseCase:
    return ListAdminEventsUseCase(SqlAlchemyEventRepository(session), membership, catalogs, persons)


def get_admin_event_use_case(
    session: AsyncSession = Depends(get_db),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    media: MediaReader = Depends(get_media_reader),
    persons: PersonReader = Depends(get_person_reader),
    recordings: AttendanceRecordReader = Depends(get_attendance_record_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> GetAdminEventUseCase:
    return GetAdminEventUseCase(
        SqlAlchemyEventRepository(session), membership, catalogs, media, persons, recordings, audit
    )


ListAdminEventsUseCaseDep = Annotated[ListAdminEventsUseCase, Depends(list_admin_events_use_case)]
GetAdminEventUseCaseDep = Annotated[GetAdminEventUseCase, Depends(get_admin_event_use_case)]
