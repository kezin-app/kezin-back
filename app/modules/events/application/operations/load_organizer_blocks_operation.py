from collections.abc import Collection, Mapping
from uuid import UUID

from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.people import PersonReader, PersonRefValue
from app.modules.events.application.dto import OrganizerBlockDto


async def load_organizer_blocks(
    *,
    persons: PersonReader,
    event_stats: OrganizerEventStatsReader,
    attendance_stats: AttendanceStatsReader,
    organizer_ids: Collection[UUID],
) -> Mapping[UUID, OrganizerBlockDto]:
    """The organizer block of cards and pages for each organizer (BRQ-02 R3, R15; BRQ-03 R9).

    The attendance rate stays empty until the organizer has 3 recorded events, and the
    cancellation figures stay empty while the organizer has no recorded held event.
    """
    ids = tuple(set(organizer_ids))
    if not ids:
        return {}
    people = await persons.get_person_refs(ids)
    created = await event_stats.get_stats(ids)
    attended = await attendance_stats.get_profile_stats(ids)
    blocks: dict[UUID, OrganizerBlockDto] = {}
    for organizer_id in ids:
        person = people.get(organizer_id) or PersonRefValue(
            user_id=organizer_id, display_name="", avatar=None, is_deleted=True, is_commercial=False
        )
        organizer_stats = created.get(organizer_id)
        attendance = attended.get(organizer_id)
        has_recorded_event = attendance is not None and attendance.recorded_events_held > 0
        blocks[organizer_id] = OrganizerBlockDto(
            person=person,
            events_created=organizer_stats.events_created if organizer_stats else 0,
            events_attended=attendance.events_attended if attendance else 0,
            attendance_rate_percent=attendance.attendance_rate_percent if attendance else None,
            cancellations_90d=(
                organizer_stats.cancellations_90d
                if organizer_stats and has_recorded_event
                else None
            ),
            force_majeure_cancellations_90d=(
                organizer_stats.force_majeure_cancellations_90d
                if organizer_stats and has_recorded_event
                else None
            ),
        )
    return blocks
