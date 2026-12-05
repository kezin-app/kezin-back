from dataclasses import replace

from app.modules.notifications.application.dto import StaffAlertDto
from app.modules.notifications.application.texts.staff_alert_message_text import (
    staff_alert_message_text,
)
from app.modules.notifications.domain.entities import StaffAlertInboxItem
from app.modules.notifications.domain.rules.staff_alerts import LISTED_OBJECT_TYPES


def to_staff_alert_dto(item: StaffAlertInboxItem, language: str) -> StaffAlertDto:
    """`AdminStaffAlert` of one stored alert, title and body rendered for `language`; an
    `object_type` outside the contract enum becomes null with its id, so one odd row never
    breaks the list. Raises `NotificationTextError` when the stored params do not fill the
    text."""
    text = staff_alert_message_text(item.alert_type, item.params, language)
    if item.object_type is not None and item.object_type not in LISTED_OBJECT_TYPES:
        item = replace(item, object_type=None, object_id=None)
    return StaffAlertDto(item=item, text=text)
