from dataclasses import dataclass, replace
from datetime import datetime

from app.modules.events.application.dto import (
    EventPhotoChoice,
    ResolvedLocation,
    Unset,
    UpdateEventCommand,
    pick,
)
from app.modules.events.domain.entities import Event, EventPhoto
from app.modules.events.domain.rules.event_validation import (
    adjust_join_policy,
    validate_cost,
    validate_photo_inputs,
    validate_restriction,
    validate_schedule,
)

SCHEDULE_OR_PLACE_FIELDS = ("start_at", "end_at", "location", "meeting_point")


@dataclass(frozen=True)
class EditedEvent:
    """The event as the edit leaves it and what the edit touched."""

    event: Event
    changed_fields: tuple[str, ...]
    schedule_or_place_changed: bool
    screened_texts_changed: bool
    new_photo_captions: tuple[EventPhotoChoice, ...]
    photos: tuple[EventPhotoChoice, ...] | None


async def apply_event_edit(
    event: Event,
    command: UpdateEventCommand,
    current_photos: tuple[EventPhoto, ...],
    *,
    now: datetime,
    location: ResolvedLocation | None,
) -> EditedEvent:
    """Applies the sent fields of an edit to the event with the field rules of create
    (BRQ-04 S2, R2-R7, A4, A5, A17) and names the fields that really changed.

    `location` is the result of the catalog checks, given when the location, the category or the
    city was sent. Nothing is written. A field sent with its current value is not a change. `type` is not
    part of the command, so it cannot change.
    """
    start_at = pick(command.start_at, event.start_at)
    end_at = pick(command.end_at, event.end_at)
    if not isinstance(command.start_at, Unset) or not isinstance(command.end_at, Unset):
        validate_schedule(start_at, end_at, now)
    updated = replace(event, start_at=start_at, end_at=end_at, updated_at=now)
    if not isinstance(command.title, Unset):
        updated = replace(updated, title=command.title.strip())
    if not isinstance(command.description, Unset):
        updated = replace(updated, description=command.description.strip())
    if not isinstance(command.languages, Unset):
        updated = replace(updated, languages=command.languages)
    if not isinstance(command.meeting_point, Unset):
        updated = replace(updated, meeting_point=command.meeting_point)
    if not isinstance(command.restriction, Unset):
        validate_restriction(command.restriction)
        updated = replace(updated, restriction=command.restriction)
    if not isinstance(command.attributes, Unset):
        attributes = command.attributes
        validate_cost(None if attributes is None else attributes.cost)
        updated = replace(
            updated,
            skill_level=None if attributes is None else attributes.skill_level,
            equipment=None if attributes is None else attributes.equipment,
            cost=None if attributes is None else attributes.cost,
        )
    if not isinstance(command.capacity, Unset) or not isinstance(command.join_policy, Unset):
        capacity = pick(command.capacity, event.capacity)
        outcome = adjust_join_policy(
            event.type, capacity, pick(command.join_policy, event.join_policy)
        )
        updated = replace(
            updated,
            capacity=capacity,
            join_policy=outcome.join_policy,
            join_policy_adjusted=outcome.adjusted,
        )
    if location is not None:
        updated = replace(
            updated,
            category_id=pick(command.category_id, event.category_id),
            city_id=pick(command.city_id, event.city_id),
            district_id=location.district_id,
            location_place_id=location.place_id,
            location_address=location.address,
            location_point=location.point,
        )
    photos: tuple[EventPhotoChoice, ...] | None = None
    new_captions: tuple[EventPhotoChoice, ...] = ()
    if not isinstance(command.photos, Unset):
        photos = command.photos
        validate_photo_inputs(
            [photo.alt_text for photo in photos], [photo.media_id for photo in photos]
        )
        known = {(photo.media_id, photo.alt_text.strip()) for photo in current_photos}
        new_captions = tuple(
            photo for photo in photos if (photo.media_id, photo.alt_text.strip()) not in known
        )
    changed = _changed_fields(event, updated, current_photos, photos)
    return EditedEvent(
        event=updated,
        changed_fields=changed,
        schedule_or_place_changed=any(field in changed for field in SCHEDULE_OR_PLACE_FIELDS),
        screened_texts_changed=any(field in changed for field in ("title", "description"))
        or bool(new_captions),
        new_photo_captions=new_captions,
        photos=photos,
    )


def _changed_fields(
    before: Event,
    after: Event,
    current_photos: tuple[EventPhoto, ...],
    photos: tuple[EventPhotoChoice, ...] | None,
) -> tuple[str, ...]:
    pairs: tuple[tuple[str, object, object], ...] = (
        ("title", before.title, after.title),
        ("description", before.description, after.description),
        ("category_id", before.category_id, after.category_id),
        ("languages", before.languages, after.languages),
        ("start_at", before.start_at, after.start_at),
        ("end_at", before.end_at, after.end_at),
        ("city_id", before.city_id, after.city_id),
        (
            "location",
            (before.location_place_id, before.location_address, before.location_point),
            (after.location_place_id, after.location_address, after.location_point),
        ),
        ("meeting_point", before.meeting_point, after.meeting_point),
        ("capacity", before.capacity, after.capacity),
        ("join_policy", before.join_policy, after.join_policy),
        ("restriction", before.restriction, after.restriction),
        (
            "attributes",
            (before.skill_level, before.equipment, before.cost),
            (after.skill_level, after.equipment, after.cost),
        ),
    )
    changed = [name for name, old, new in pairs if old != new]
    if photos is not None and [(photo.media_id, photo.alt_text.strip()) for photo in photos] != [
        (photo.media_id, photo.alt_text) for photo in current_photos
    ]:
        changed.append("photos")
    return tuple(changed)
