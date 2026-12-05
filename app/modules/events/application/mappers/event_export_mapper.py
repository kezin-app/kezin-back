"""The events section of a user's data export (BRQ-02 S6.1, R8, AC10). Pure.

Only the requesting user's own events, saves and edit history. Participants, waitlisted users and
guests appear nowhere, not even as a count of identified people.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from app.modules.events.domain.entities import EventChange, ExportedEvent


def export_section(
    events: Sequence[ExportedEvent], saves: Sequence[tuple[UUID, datetime]]
) -> Mapping[str, object]:
    return {
        "organized_events": [_event(event) for event in events],
        "saved_events": [
            {"event_id": str(event_id), "saved_at": saved_at.isoformat()}
            for event_id, saved_at in saves
        ],
    }


def _event(event: ExportedEvent) -> dict[str, object]:
    return {
        "event_id": str(event.id),
        "type": event.type.value,
        "state": event.state.value,
        "title": event.title,
        "description": event.description,
        "category_id": str(event.category_id),
        "languages": list(event.languages),
        "city_id": str(event.city_id),
        "start_at": event.start_at.isoformat(),
        "end_at": event.end_at.isoformat(),
        "address": event.location_address,
        "capacity": event.capacity,
        "join_policy": event.join_policy.value,
        "created_at": event.created_at.isoformat(),
        "first_published_at": _iso(event.first_published_at),
        "completed_at": _iso(event.completed_at),
        "cancelled_at": _iso(event.cancelled_at),
        "cancel_reason_code": event.cancel_reason_code.value if event.cancel_reason_code else None,
        "cancel_reason_text": event.cancel_reason_text,
        "photo_alt_texts": list(event.photo_alt_texts),
        "edit_history": [_change(change) for change in event.changes],
    }


def _change(change: EventChange) -> dict[str, object]:
    return {
        "changed_at": change.changed_at.isoformat(),
        "changed_fields": list(change.changed_fields),
        "previous_values": change.old_values,
        "within_two_hours_of_start": change.within_two_hours_of_start,
        "counted_as_cancellation": change.counted_as_cancellation,
    }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None
