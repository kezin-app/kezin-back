"""`notifications.send_staff_web_push` (story 20-14; BRQ-13 A2, R7; Decision D-35)."""

import asyncio
from uuid import UUID, uuid4

import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.notifications.application.use_cases.send_staff_web_push import (
    SendStaffWebPushUseCase,
)
from app.modules.notifications.domain.entities import NewStaffAlert
from app.modules.notifications.domain.enums import StaffAlertType
from tests.notifications.application.use_cases._staff_doubles import (
    NOW,
    Accounts,
    StaffAlerts,
    StaffCredentials,
    staff_state,
)
from tests.notifications.application.use_cases._staff_push_doubles import (
    StaffCipher,
    StaffTokens,
    WebPush,
)

MODERATOR, SUPPORT, DISABLED, OUTSIDER = (uuid4() for _ in range(4))


def _alert(alerts: StaffAlerts, **changes: object) -> NewStaffAlert:
    values: dict[str, object] = {
        "id": uuid4(),
        "alert_type": StaffAlertType.CASE_DEADLINE_80,
        "roles": ("moderator",),
        "recipient_user_id": None,
        "object_type": "case",
        "object_id": uuid4(),
        "params": {"case_number": "2026-014", "due_at": NOW.isoformat()},
        "created_at": NOW,
    }
    values.update(changes)
    alert = NewStaffAlert(**values)  # type: ignore[arg-type]
    asyncio.run(alerts.insert(alert))
    return alert


def _run(alerts: StaffAlerts, tokens: StaffTokens, push: WebPush, alert_id: UUID) -> int:
    use_case = SendStaffWebPushUseCase(
        alerts,  # type: ignore[arg-type]
        tokens,  # type: ignore[arg-type]
        Accounts(staff={"moderator": [MODERATOR, DISABLED], "support": [SUPPORT]}),
        StaffCredentials(
            {
                MODERATOR: staff_state("m@example.com"),
                SUPPORT: staff_state("s@example.com"),
                DISABLED: staff_state("d@example.com", state="disabled"),
                OUTSIDER: staff_state("o@example.com"),
            }
        ),
        push,
        StaffCipher(),
    )
    return asyncio.run(use_case.execute(alert_id))


def test_each_token_of_the_roles_gets_a_data_only_push_with_title_and_ids() -> None:
    alerts, tokens, push = StaffAlerts(), StaffTokens(), WebPush()
    alert = _alert(alerts)
    tokens.add(MODERATOR, b"moderator-token-0123", "en")
    tokens.add(MODERATOR, b"moderator-second-01", "kk")
    tokens.add(DISABLED, b"disabled-token-0123", "en")
    tokens.add(SUPPORT, b"support-token-01234", "en")
    tokens.add(OUTSIDER, b"outsider-token-0123", "en")

    sent = _run(alerts, tokens, push, alert.id)

    assert sent == 2
    by_token = {n.device_tokens[0]: n for n in push.sent}
    assert set(by_token) == {"moderator-token-0123", "moderator-second-01"}
    english = by_token["moderator-token-0123"]
    assert english.title == "" and english.body == ""
    assert english.payload == {
        "title": "Case deadline approaching",
        "alert_id": str(alert.id),
        "object_type": "case",
        "object_id": str(alert.object_id),
    }
    assert by_token["moderator-second-01"].payload["title"] != "Case deadline approaching"
    assert "2026-014" not in repr(push.sent)


def test_an_addressed_alert_goes_to_its_recipient_only() -> None:
    alerts, tokens, push = StaffAlerts(), StaffTokens(), WebPush()
    alert = _alert(alerts, recipient_user_id=SUPPORT, roles=("super_admin",))
    tokens.add(MODERATOR, b"moderator-token-0123")
    tokens.add(SUPPORT, b"support-token-01234")

    assert _run(alerts, tokens, push, alert.id) == 1
    assert [n.device_tokens for n in push.sent] == [("support-token-01234",)]


@pytest.mark.parametrize(
    "alert_type", [StaffAlertType.CASE_OVERDUE, StaffAlertType.INCIDENT_DEADLINE_75]
)
def test_only_the_eighty_percent_alert_is_pushed(alert_type: StaffAlertType) -> None:
    alerts, tokens, push = StaffAlerts(), StaffTokens(), WebPush()
    alert = _alert(alerts, alert_type=alert_type, params={"case_number": "1"})
    tokens.add(MODERATOR, b"moderator-token-0123")

    assert _run(alerts, tokens, push, alert.id) == 0 and not push.sent


def test_a_missing_alert_or_no_token_sends_nothing() -> None:
    alerts, tokens, push = StaffAlerts(), StaffTokens(), WebPush()
    alert = _alert(alerts)

    assert _run(alerts, tokens, push, uuid4()) == 0
    assert _run(alerts, tokens, push, alert.id) == 0 and not push.sent


def test_an_object_type_outside_the_alert_list_enum_is_left_out_with_its_id() -> None:
    alerts, tokens, push = StaffAlerts(), StaffTokens(), WebPush()
    alert = _alert(alerts, object_type="retired_kind")
    tokens.add(MODERATOR, b"moderator-token-0123", "en")

    _run(alerts, tokens, push, alert.id)

    assert set(push.sent[0].payload) == {"title", "alert_id"}


def test_a_rejected_or_undecryptable_token_is_deleted() -> None:
    alerts, tokens, push = StaffAlerts(), StaffTokens(), WebPush(rejected=["gone-token-0123456"])
    alert = _alert(alerts)
    rejected = tokens.add(MODERATOR, b"gone-token-0123456")
    broken = tokens.add(MODERATOR, b"broken-token-01234")
    nokey = tokens.add(MODERATOR, b"nokey-token-012345")
    good = tokens.add(MODERATOR, b"good-token-0123456")

    assert _run(alerts, tokens, push, alert.id) == 1
    assert tokens.deleted == [rejected, broken]
    assert set(tokens.rows) == {nokey, good}


def test_a_provider_outage_for_every_token_raises_so_the_job_retries() -> None:
    alerts, tokens = StaffAlerts(), StaffTokens()
    alert = _alert(alerts)
    tokens.add(MODERATOR, b"moderator-token-0123")

    with pytest.raises(DependencyUnavailableError):
        _run(alerts, tokens, WebPush(down=["moderator-token-0123"]), alert.id)


def test_one_failed_token_does_not_retry_the_delivered_ones() -> None:
    alerts, tokens = StaffAlerts(), StaffTokens()
    alert = _alert(alerts, roles=("moderator", "support"))
    tokens.add(MODERATOR, b"moderator-token-0123")
    tokens.add(SUPPORT, b"support-token-01234")

    push = WebPush(down=["moderator-token-0123"])

    assert _run(alerts, tokens, push, alert.id) == 1
