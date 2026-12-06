import pytest

from app.modules.notifications.domain.enums import (
    NotificationPushAction,
    NotificationType,
    NotificationVariant,
)
from app.modules.notifications.domain.rules.catalog import (
    ALLOWED_VARIANTS,
    accepts_recipient_status,
    is_allowed_variant,
    push_actions,
)

T = NotificationType
V = NotificationVariant


def test_every_type_has_its_variants_and_every_variant_belongs_to_a_type() -> None:
    assert set(ALLOWED_VARIANTS) == set(NotificationType)
    used = {variant for variants in ALLOWED_VARIANTS.values() for variant in variants}
    assert used - {None} == set(NotificationVariant)


def test_variants_follow_the_data_model() -> None:
    assert is_allowed_variant(T.JOIN_REQUEST_DECIDED, V.DECLINED)
    assert is_allowed_variant(T.EVENT_REVIEW_STATUS, V.DECLINED)
    assert is_allowed_variant(T.CHAT_MESSAGE, None)
    assert not is_allowed_variant(T.JOIN_REQUEST_DECIDED, None)
    assert not is_allowed_variant(T.CASE_UPDATE, V.APPROVED)


def test_push_actions() -> None:
    assert push_actions(T.REMINDER_24H) == (NotificationPushAction.CONFIRM_ATTENDANCE,)
    assert push_actions(T.MARKETING_RECOMMENDATION) == (NotificationPushAction.TURN_OFF_MARKETING,)
    assert push_actions(T.MARKETING_NEWS) == (NotificationPushAction.TURN_OFF_MARKETING,)
    assert push_actions(T.REMINDER_2H) == ()


@pytest.mark.parametrize(
    ("notification_type", "variant", "status", "accepted"),
    [
        (NotificationType.ACCOUNT_SECURITY, NotificationVariant.NEW_SIGN_IN, "active", True),
        (
            NotificationType.ACCOUNT_SECURITY,
            NotificationVariant.DELETION_CONFIRMED,
            "deletion_requested",
            True,
        ),
        (
            NotificationType.ACCOUNT_SECURITY,
            NotificationVariant.SIGNED_OUT_ELSEWHERE,
            "deletion_requested",
            False,
        ),
        (NotificationType.DATA_EXPORT, NotificationVariant.READY, "deletion_requested", False),
        (NotificationType.DATA_EXPORT, NotificationVariant.READY, "banned", False),
        (
            NotificationType.ACCOUNT_SECURITY,
            NotificationVariant.DELETION_CONFIRMED,
            "deleted",
            False,
        ),
        (
            NotificationType.ACCOUNT_SECURITY,
            NotificationVariant.DELETION_CONFIRMED,
            "suspended",
            False,
        ),
        (NotificationType.DECISION_APPLIED, NotificationVariant.APPLIED, "suspended", True),
        (NotificationType.DECISION_APPLIED, NotificationVariant.APPLIED, "banned", True),
        (NotificationType.DECISION_APPLIED, NotificationVariant.LIFTED, "active", True),
        (
            NotificationType.DECISION_APPLIED,
            NotificationVariant.APPLIED,
            "deletion_requested",
            False,
        ),
        (NotificationType.DECISION_APPLIED, NotificationVariant.APPLIED, "deleted", False),
        (NotificationType.CASE_UPDATE, NotificationVariant.ANSWERED, "banned", False),
    ],
)
def test_only_active_accounts_are_recipients_except_for_deletion_confirmed_and_n11(
    notification_type: NotificationType,
    variant: NotificationVariant,
    status: str,
    accepted: bool,
) -> None:
    assert accepts_recipient_status(notification_type, variant, status) is accepted
