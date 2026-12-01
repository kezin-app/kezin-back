from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_join_rights import EventJoinRightReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.media import MediaReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.people import PersonReader
from app.common.contracts.place_catalog import PlaceCatalogReader
from app.core.database import get_db
from app.core.dependencies import (
    get_attendance_stats_reader,
    get_block_reader,
    get_catalog_reader,
    get_event_join_right_reader,
    get_event_membership_reader,
    get_media_reader,
    get_organizer_event_stats_reader,
    get_person_reader,
    get_place_catalog_reader,
)
from app.core.security import guest_rate_limit
from app.modules.events.application.use_cases.get_event import GetEventUseCase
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
