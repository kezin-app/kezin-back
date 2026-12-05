import logging

from app.common.authorization.entities import StaffPrincipal
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.notifications.application.dto import StaffAlertDto, StaffAlertPageDto
from app.modules.notifications.application.mappers.staff_alert_mapper import to_staff_alert_dto
from app.modules.notifications.application.texts.notification_message_text import (
    NotificationTextError,
)
from app.modules.notifications.domain.entities import StaffAlertInboxItem
from app.modules.notifications.domain.enums import StaffAlertType
from app.modules.notifications.domain.interfaces.repositories import StaffAlertInboxRepository
from app.modules.notifications.domain.rules.staff_alerts import (
    LISTED_ALERT_TYPES,
    STAFF_ALERT_SORT_KEY,
)

logger = logging.getLogger(__name__)


class ListStaffAlertsUseCase:
    """`admin_notifications_list_staff_alerts` (notifications.admin.yaml; BRQ-13 A2, A13, A14,
    A17, AC3, AC13, R11).

    The alerts addressed to the signed-in staff member, by name or by role, newest first by
    default; `unread_only` keeps the ones this member has not read, `alert_type` one type. Only
    the types of `AdminStaffAlertType` are listed. The only sort key is `created_at`, anything
    else is `INVALID_SORT_KEY`. `unread_count` is the sidebar badge: every unread alert of the
    member, whatever the page filters. An alert whose text cannot be rendered is left out of the
    page and logged; the totals still count it. Read only, not audited (no personal data)."""

    def __init__(self, inbox: StaffAlertInboxRepository) -> None:
        self._inbox = inbox

    async def execute(
        self,
        principal: StaffPrincipal,
        request: BaseListRequest,
        *,
        unread_only: bool,
        alert_type: StaffAlertType | None,
        language: str,
    ) -> StaffAlertPageDto:
        if request.sort_key != STAFF_ALERT_SORT_KEY:
            raise InvalidSortKeyError(request.sort_key, [STAFF_ALERT_SORT_KEY])
        role = principal.role.value
        alert_types = LISTED_ALERT_TYPES if alert_type is None else frozenset({alert_type})
        items, total = await self._inbox.list_visible(
            principal.user_id,
            role,
            alert_types=alert_types,
            unread_only=unread_only,
            newest_first=request.sorting_method == SortingMethod.DESC,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        unread_count = await self._inbox.count_unread(
            principal.user_id, role, alert_types=LISTED_ALERT_TYPES
        )
        rendered = (_render(item, language) for item in items)
        return StaffAlertPageDto(
            items=tuple(dto for dto in rendered if dto is not None),
            unread_count=unread_count,
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )


def _render(item: StaffAlertInboxItem, language: str) -> StaffAlertDto | None:
    try:
        return to_staff_alert_dto(item, language)
    except NotificationTextError:
        logger.error(
            "staff_alert_render_failed",
            extra={"alert_id": str(item.id), "alert_type": item.alert_type.value},
            exc_info=True,
        )
        return None
