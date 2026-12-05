from app.modules.notifications.application.dto import StaffAlertDto
from app.modules.notifications.application.texts.staff_alert_message_text import (
    staff_alert_message_text,
)
from app.modules.notifications.domain.entities import StaffAlertInboxItem


def to_staff_alert_dto(item: StaffAlertInboxItem, language: str) -> StaffAlertDto:
    """`AdminStaffAlert` of one stored alert, title and body rendered for `language`. Raises
    `NotificationTextError` when the stored params do not fill the text."""
    return StaffAlertDto(
        item=item, text=staff_alert_message_text(item.alert_type, item.params, language)
    )
