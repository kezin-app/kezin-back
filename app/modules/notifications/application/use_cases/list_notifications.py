import logging
from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.notifications.application.dto import CenterItemDto, CenterPageDto
from app.modules.notifications.application.texts.notification_message_text import (
    NotificationTextError,
    notification_message_text,
)
from app.modules.notifications.domain.entities import CenterItem
from app.modules.notifications.domain.enums import NotificationType
from app.modules.notifications.domain.interfaces.repositories import NotificationRepository
from app.modules.notifications.domain.rules.params import LOCATION_KEYS

logger = logging.getLogger(__name__)

SORT_KEY = "created_at"


class ListNotificationsUseCase:
    """`notifications_list_notifications` (BRQ-10 S3, A2, A9, R5, R6, AC9, AC10; BRQ-12 S6, AC16).

    The caller's live items (last 30 days, never a dropped one), newest first by default; the
    only sort key is `created_at`, anything else is `INVALID_SORT_KEY`. Titles and messages are
    rendered for `language`; event titles are returned as written.

    An N7 item stores no location for a private event. Its address is read at render time
    through one `EventReader.get_viewer_summaries` call for the page, which returns it only to
    a member (Decision Q-NOTIFICATIONS-11); anyone else reads "see the event". An item the
    catalog cannot render is left out of the page and logged, so one bad row never hides the
    tab; the page totals still count it. A failing event read fails the request. Read only."""

    def __init__(
        self,
        notifications: NotificationRepository,
        events: EventReader,
        clock: Clock = utc_now,
    ) -> None:
        self._notifications = notifications
        self._events = events
        self._clock = clock

    async def execute(
        self, user_id: UUID, request: BaseListRequest, language: str
    ) -> CenterPageDto:
        if request.sort_key != SORT_KEY:
            raise InvalidSortKeyError(request.sort_key, [SORT_KEY])
        now = self._clock()
        items = await self._notifications.list_center_page(
            user_id,
            now=now,
            newest_first=request.sorting_method == SortingMethod.DESC,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        total = await self._notifications.count_center_items(user_id, now=now)
        locations = await self._member_locations(items, user_id, language)
        rendered = (_render(item, language, _member_location(item, locations)) for item in items)
        return CenterPageDto(
            items=tuple(dto for dto in rendered if dto is not None),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )

    async def _member_locations(
        self, items: Sequence[CenterItem], user_id: UUID, language: str
    ) -> Mapping[UUID, str]:
        event_ids = list(
            dict.fromkeys(
                event_id
                for item in items
                if _needs_member_location(item) and (event_id := _event_id(item)) is not None
            )
        )
        if not event_ids:
            return {}
        summaries = await self._events.get_viewer_summaries(event_ids, user_id, language)
        return {
            event_id: summary.place_text
            for event_id, summary in summaries.items()
            if summary.place_text
        }


def _needs_member_location(item: CenterItem) -> bool:
    return item.type is NotificationType.REMINDER_2H and not any(
        item.params.get(key) for key in LOCATION_KEYS
    )


def _event_id(item: CenterItem) -> UUID | None:
    return item.event_id or item.target.event_id


def _member_location(item: CenterItem, locations: Mapping[UUID, str]) -> str | None:
    event_id = _event_id(item)
    if event_id is None or not _needs_member_location(item):
        return None
    return locations.get(event_id)


def _render(item: CenterItem, language: str, member_location: str | None) -> CenterItemDto | None:
    try:
        text = notification_message_text(
            item.type,
            item.variant,
            item.params,
            language,
            member_location=member_location,
        )
    except NotificationTextError:
        logger.error(
            "notification_render_failed",
            extra={
                "notification_id": str(item.id),
                "notification_type": item.type.value,
                "variant": item.variant.value if item.variant else None,
            },
            exc_info=True,
        )
        return None
    return CenterItemDto(item=item, text=text)
