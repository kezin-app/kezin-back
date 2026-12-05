from dataclasses import replace

import pytest

from app.modules.notifications.application.mappers.staff_alert_mapper import to_staff_alert_dto
from app.modules.notifications.application.texts.notification_message_text import (
    NotificationTextError,
)
from app.modules.notifications.domain.enums import StaffAlertType
from tests.notifications.application.use_cases._staff_inbox_doubles import inbox_item


def test_the_alert_keeps_its_ids_and_gets_texts_for_the_language() -> None:
    item = inbox_item(StaffAlertType.INCIDENT_REGISTERED, params={"incident_number": "I-7"})

    dto = to_staff_alert_dto(item, "kk")

    assert dto.item is item
    assert "I-7" in dto.text.message
    assert dto.text.title


def test_missing_params_raise_the_text_error() -> None:
    with pytest.raises(NotificationTextError):
        to_staff_alert_dto(inbox_item(StaffAlertType.INCIDENT_REGISTERED), "en")


def test_an_object_type_outside_the_contract_enum_is_answered_as_null() -> None:
    item = replace(inbox_item(), object_type="retired_object")

    dto = to_staff_alert_dto(item, "en")

    assert (dto.item.object_type, dto.item.object_id) == (None, None)
