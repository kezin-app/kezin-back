import pytest

from app.modules.users.domain.enums import AccountHoldKind
from app.modules.users.domain.rules.moderation_holds import (
    flags_suspected_minor,
    hold_kind_for_action,
    hold_reason_code,
)


@pytest.mark.parametrize(
    ("action_type", "target_type", "expected"),
    [
        ("suspend", "user", AccountHoldKind.SUSPENSION),
        ("ban", "user", AccountHoldKind.BAN),
        ("warn", "user", None),
        ("restrict", "user", None),
        ("hide_content", "user", None),
        ("suspend", "event", None),
        ("ban", "message", None),
    ],
)
def test_only_suspend_and_ban_of_an_account_add_a_hold(
    action_type: str, target_type: str, expected: AccountHoldKind | None
) -> None:
    assert hold_kind_for_action(action_type, target_type) is expected


def test_only_a_suspected_minor_suspension_flags_the_identity() -> None:
    assert flags_suspected_minor(AccountHoldKind.SUSPENSION, True) is True
    assert flags_suspected_minor(AccountHoldKind.SUSPENSION, False) is False
    assert flags_suspected_minor(AccountHoldKind.BAN, True) is False
    assert flags_suspected_minor(None, True) is False


def test_the_reason_code_is_the_lowercased_rule_code() -> None:
    assert hold_reason_code("P19") == "p19"
    assert hold_reason_code(None) is None
    assert hold_reason_code("") is None
