from uuid import uuid4

import pytest

from app.modules.notifications.domain.enums import DeliveryStatus
from app.modules.notifications.domain.rules.account_notices import (
    QUEUED_STATUSES,
    has_other_device,
    notifies_new_sign_in,
    notifies_signed_out_elsewhere,
    withdraws_marketing,
)


def test_only_app_sessions_announce_a_new_sign_in() -> None:
    assert notifies_new_sign_in("app")
    assert not notifies_new_sign_in("staff")


def test_a_sign_in_is_new_only_next_to_a_device_of_another_session() -> None:
    new, other = uuid4(), uuid4()

    assert has_other_device([new, other], new)
    assert not has_other_device([new], new)
    assert not has_other_device([], new)


@pytest.mark.parametrize(
    ("reason", "notifies"),
    [
        ("revoked_by_user", True),
        ("sign_out", False),
        ("expired", False),
        ("account_status", False),
        ("account_linked", False),
        ("token_reuse", False),
        ("idle_timeout", False),
    ],
)
def test_only_a_session_ended_by_the_user_elsewhere_is_announced(
    reason: str, notifies: bool
) -> None:
    assert notifies_signed_out_elsewhere(reason) is notifies


@pytest.mark.parametrize(
    ("consent_type", "granted", "withdraws"),
    [("c5", False, True), ("c5", True, False), ("c1", False, False), ("c2", False, False)],
)
def test_only_a_c5_withdrawal_drops_marketing(
    consent_type: str, granted: bool, withdraws: bool
) -> None:
    assert withdraws_marketing(consent_type, granted) is withdraws


def test_queued_means_not_yet_pushed() -> None:
    assert QUEUED_STATUSES == {DeliveryStatus.PENDING, DeliveryStatus.HELD, DeliveryStatus.SENDING}
