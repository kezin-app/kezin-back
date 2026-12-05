"""events `ModerationTargetReader` for `event` and `photo` (`_ports.md`; BRQ-11 S1 step 3, A12;
BRQ-13 S1 step 3; BRQ-12 A2).

The snapshot is a copy of the event as the case is opened. `target_id` is the event id for
`event` and the media id for `photo`; a photo is found through the `event_photos` row that
holds it. A target is not found when the event does not exist or is deleted, or when the viewer
could not open it: a guest sees Published Public Events only, a signed-in viewer also the
events they organize and the Private Events they joined. Only events tables and the membership
port are read. The exact address is copied only for a Public Event or the viewer's own event.
"""

from typing import Any
from uuid import UUID

from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.moderation_targets import ModerationTargetSnapshot
from app.modules.events.domain.entities import Event
from app.modules.events.domain.enums import EventState, EventType
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository

EVENT = "event"
PHOTO = "photo"
TITLE_MAX_LENGTH = 200
REPORTABLE_STATES = frozenset({EventState.PUBLISHED, EventState.COMPLETED})


class EventsModerationTargetReader:
    supported_types: frozenset[str] = frozenset({EVENT, PHOTO})

    def __init__(
        self, repository: EventLifecycleRepository, membership: EventMembershipReader
    ) -> None:
        self._repository = repository
        self._membership = membership

    async def snapshot(
        self, target_type: str, target_id: UUID, viewer_id: UUID | None
    ) -> ModerationTargetSnapshot | None:
        if target_type not in self.supported_types:
            return None
        media_id: UUID | None = None
        event_id = target_id
        if target_type == PHOTO:
            photo = await self._repository.find_photo_by_media_id(target_id)
            if photo is None:
                return None
            media_id, event_id = photo.media_id, photo.event_id
        event = await self._repository.get_event(event_id)
        if event is None or not await self._may_open(event, viewer_id):
            return None
        photos = await self._repository.list_photos(event.id)
        if media_id is not None:
            return ModerationTargetSnapshot(
                target_type=PHOTO,
                target_id=media_id,
                owner_user_id=event.organizer_id,
                title=f"Photo of {event.title}"[:TITLE_MAX_LENGTH],
                payload={
                    "kind": PHOTO,
                    "media_id": str(media_id),
                    "event_id": str(event.id),
                    "alt_text": next(
                        (photo.alt_text for photo in photos if photo.media_id == media_id), ""
                    ),
                },
                media_ids=(media_id,),
                is_removed=_is_removed(event),
            )
        return ModerationTargetSnapshot(
            target_type=EVENT,
            target_id=event.id,
            owner_user_id=event.organizer_id,
            title=event.title[:TITLE_MAX_LENGTH],
            payload=_event_payload(event, viewer_id),
            media_ids=tuple(photo.media_id for photo in photos),
            is_removed=_is_removed(event),
        )

    async def _may_open(self, event: Event, viewer_id: UUID | None) -> bool:
        if viewer_id is not None and event.organizer_id == viewer_id:
            return True
        if event.state not in REPORTABLE_STATES:
            return False
        if event.type is EventType.PUBLIC:
            return True
        return viewer_id is not None and await self._membership.is_joined(event.id, viewer_id)


def _is_removed(event: Event) -> bool:
    return event.removed_at is not None


def _event_payload(event: Event, viewer_id: UUID | None) -> dict[str, Any]:
    shows_address = event.type is EventType.PUBLIC or viewer_id == event.organizer_id
    return {
        "event_id": str(event.id),
        "organizer_id": str(event.organizer_id),
        "type": event.type.value,
        "state": event.state.value,
        "title": event.title,
        "description": event.description,
        "category_id": str(event.category_id),
        "city_id": str(event.city_id),
        "languages": [language.value for language in event.languages],
        "start_at": event.start_at.isoformat(),
        "end_at": event.end_at.isoformat(),
        "capacity": event.capacity,
        "location_address": event.location_address if shows_address else None,
    }
