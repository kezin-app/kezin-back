import pytest

from app.modules.notifications.domain.entities import SettingChange
from app.modules.notifications.domain.enums import NotificationType as T
from app.modules.notifications.domain.exceptions import NotificationTypeLockedError
from app.modules.notifications.domain.rules.catalog import LOCKED_TYPES, OPTIONAL_TYPES
from app.modules.notifications.domain.rules.settings import setting_rows, switches_to_store

LOCKED = (
    T.WAITLIST_PROMOTED,
    T.EVENT_CHANGED,
    T.EVENT_CANCELLED,
    T.EVENT_REVIEW_STATUS,
    T.CASE_UPDATE,
    T.DECISION_APPLIED,
    T.ACCOUNT_SECURITY,
    T.DATA_EXPORT,
)


def test_defaults_are_fifteen_rows_all_on_in_n_order() -> None:
    rows = setting_rows({})

    assert [row.type for row in rows] == [
        T.JOIN_REQUEST_RECEIVED,
        T.JOIN_REQUEST_DECIDED,
        T.WAITLIST_PROMOTED,
        T.EVENT_CHANGED,
        T.EVENT_CANCELLED,
        T.REMINDER_24H,
        T.REMINDER_2H,
        T.EVENT_REVIEW_STATUS,
        T.CHAT_MESSAGE,
        T.CASE_UPDATE,
        T.DECISION_APPLIED,
        T.EVENT_INVITATION,
        T.ACCOUNT_SECURITY,
        T.DATA_EXPORT,
        T.CHECK_OFF_REMINDER,
    ]
    assert all(row.enabled for row in rows)
    assert {row.type for row in rows if not row.can_disable} == set(LOCKED)
    assert set(LOCKED) == LOCKED_TYPES


def test_a_stored_switch_turns_an_optional_type_off() -> None:
    rows = {row.type: row for row in setting_rows({T.CHAT_MESSAGE: False, T.REMINDER_2H: True})}

    assert rows[T.CHAT_MESSAGE].enabled is False
    assert rows[T.CHAT_MESSAGE].can_disable is True
    assert rows[T.REMINDER_2H].enabled is True


def test_a_locked_type_always_reads_on() -> None:
    rows = {row.type: row for row in setting_rows({T.EVENT_CANCELLED: False})}

    assert rows[T.EVENT_CANCELLED].enabled is True


@pytest.mark.parametrize("locked", LOCKED)
def test_turning_a_locked_type_off_is_refused(locked: T) -> None:
    with pytest.raises(NotificationTypeLockedError) as raised:
        switches_to_store([SettingChange(T.CHAT_MESSAGE, False), SettingChange(locked, False)])

    assert raised.value.code == "NOTIFICATION_TYPE_LOCKED"


def test_turning_a_locked_type_on_is_a_no_op() -> None:
    assert switches_to_store(
        [SettingChange(T.ACCOUNT_SECURITY, True), SettingChange(T.REMINDER_24H, False)]
    ) == {T.REMINDER_24H: False}


def test_the_last_change_of_a_type_wins() -> None:
    assert switches_to_store(
        [SettingChange(T.CHAT_MESSAGE, False), SettingChange(T.CHAT_MESSAGE, True)]
    ) == {T.CHAT_MESSAGE: True}


def test_marketing_types_are_never_stored() -> None:
    assert switches_to_store([SettingChange(T.MARKETING_RECOMMENDATION, False)]) == {}
    assert T.MARKETING_RECOMMENDATION not in OPTIONAL_TYPES
