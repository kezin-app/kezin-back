from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from app.common.contracts.event_facts import EventRefValue, EventViewerSummary
from app.modules.notifications.domain.entities import CenterItem, NotificationTarget
from app.modules.notifications.domain.enums import (
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
USER = uuid4()


def center_item(**changes: object) -> CenterItem:
    event_id = uuid4()
    item = CenterItem(
        id=uuid4(),
        type=NotificationType.JOIN_REQUEST_DECIDED,
        variant=NotificationVariant.APPROVED,
        params={"event_title": "Board games"},
        event_id=event_id,
        event_title="Board games",
        target=NotificationTarget(type=NotificationTargetType.EVENT, event_id=event_id),
        created_at=NOW - timedelta(hours=1),
        is_read=False,
        counts_in_badge=True,
    )
    return replace(item, **changes)  # type: ignore[arg-type]


class CenterRepository:
    """The center part of `NotificationRepository` over a list of a single user's live items."""

    def __init__(self, items: Sequence[CenterItem] = ()) -> None:
        self.items = list(items)
        self.calls: list[tuple[str, object]] = []

    async def list_center_page(
        self, user_id: UUID, *, now: datetime, newest_first: bool, offset: int, limit: int
    ) -> list[CenterItem]:
        self.calls.append(("list", (user_id, now, newest_first, offset, limit)))
        ordered = sorted(self.items, key=lambda item: item.created_at, reverse=newest_first)
        return ordered[offset : offset + limit]

    async def count_center_items(self, user_id: UUID, *, now: datetime) -> int:
        return len(self.items)

    async def count_unread_in_badge(self, user_id: UUID, *, now: datetime) -> int:
        self.calls.append(("count_unread", (user_id, now)))
        return sum(1 for item in self.items if not item.is_read and item.counts_in_badge)

    async def mark_read(self, user_id: UUID, notification_id: UUID, *, now: datetime) -> bool:
        self.calls.append(("mark_read", (user_id, notification_id, now)))
        for index, item in enumerate(self.items):
            if item.id == notification_id:
                self.items[index] = replace(item, is_read=True)
                return True
        return False

    async def mark_all_read(self, user_id: UUID, *, now: datetime) -> None:
        self.calls.append(("mark_all_read", (user_id, now)))
        self.items = [replace(item, is_read=True) for item in self.items]


class UnitOfWork:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        raise AssertionError("not used")


class EventSummaries:
    """`EventReader.get_viewer_summaries` with the addresses a viewer may see."""

    def __init__(self, places: Mapping[UUID, str | None] | None = None) -> None:
        self.places = dict(places or {})
        self.calls: list[tuple[list[UUID], UUID, str]] = []

    async def get_viewer_summaries(
        self, event_ids: Sequence[UUID], viewer_id: UUID, language: str
    ) -> Mapping[UUID, EventViewerSummary]:
        self.calls.append((list(event_ids), viewer_id, language))
        return {
            event_id: EventViewerSummary(
                ref=EventRefValue(
                    event_id=event_id,
                    title="Board games",
                    type="private",
                    state="published",
                    start_at=NOW,
                    end_at=NOW + timedelta(hours=2),
                ),
                cover=None,
                place_text=self.places[event_id],
                cancellation_reason=None,
            )
            for event_id in event_ids
            if event_id in self.places
        }
