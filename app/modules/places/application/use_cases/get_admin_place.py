from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_activity import EventActivityReader
from app.common.contracts.media import MediaReader
from app.common.contracts.people import PersonReader
from app.modules.places.application.dto import AdminPlaceDto
from app.modules.places.application.operations.load_admin_place_operation import load_admin_place
from app.modules.places.domain.interfaces.repositories import (
    AdminPlaceRepository,
    PlaceRepository,
)
from app.modules.places.domain.rules.checked_at import local_today


class GetAdminPlaceUseCase:
    """`admin_places_get_place` (places.admin.yaml; BRQ-13 S6; BRQ-04 4.7).

    Roles: super_admin, admin, moderator, support. A place of any state, with every curated
    field. Read only; the clock is read once for the 90-day flag.
    """

    def __init__(
        self,
        places: PlaceRepository,
        admin_places: AdminPlaceRepository,
        catalogs: CatalogReader,
        activity: EventActivityReader,
        media: MediaReader,
        people: PersonReader,
        clock: Clock = utc_now,
    ) -> None:
        self._places = places
        self._admin_places = admin_places
        self._catalogs = catalogs
        self._activity = activity
        self._media = media
        self._people = people
        self._clock = clock

    async def execute(self, place_id: UUID) -> AdminPlaceDto:
        return await load_admin_place(
            self._places,
            self._admin_places,
            self._catalogs,
            self._activity,
            self._media,
            self._people,
            place_id,
            local_today(self._clock()),
        )
