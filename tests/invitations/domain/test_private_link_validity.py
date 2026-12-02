from datetime import UTC, datetime, timedelta

import pytest

from app.modules.invitations.domain.enums import ExpiredReason, PrivateLinkStatus
from app.modules.invitations.domain.rules.private_link_validity import (
    LinkVerdict,
    is_cancelled_variant,
    judge_link,
)

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
START = NOW + timedelta(days=2)


def _judge(**overrides: object) -> LinkVerdict:
    values: dict[str, object] = {
        "status": PrivateLinkStatus.ACTIVE,
        "expires_at": None,
        "max_uses": None,
        "uses_count": 0,
        "event_start_at": START,
        "event_state": "published",
        "now": NOW,
    }
    values.update(overrides)
    return judge_link(**values)  # type: ignore[arg-type]


def test_an_active_link_of_a_published_event_is_usable() -> None:
    assert _judge() is LinkVerdict.USABLE


@pytest.mark.parametrize(
    "status", [PrivateLinkStatus.REVOKED, PrivateLinkStatus.REPLACED, PrivateLinkStatus.EXPIRED]
)
def test_an_ended_link_is_inactive(status: PrivateLinkStatus) -> None:
    assert _judge(status=status) is LinkVerdict.INACTIVE


@pytest.mark.parametrize("state", ["draft", "under_review", "hidden"])
def test_a_frozen_event_freezes_the_link_without_expiring_it(state: str) -> None:
    verdict = _judge(event_state=state, expires_at=NOW - timedelta(hours=1))

    assert verdict is LinkVerdict.FROZEN
    assert verdict.expired_reason is None


def test_a_cancelled_event_makes_the_link_inactive_and_a_completed_one_started() -> None:
    assert _judge(event_state="cancelled") is LinkVerdict.INACTIVE
    assert _judge(event_state="completed") is LinkVerdict.EXPIRE_EVENT_STARTED


def test_the_expiry_time_is_exclusive() -> None:
    assert _judge(expires_at=NOW + timedelta(seconds=1)) is LinkVerdict.USABLE
    verdict = _judge(expires_at=NOW)
    assert verdict is LinkVerdict.EXPIRE_EXPIRES_AT
    assert verdict.expired_reason is ExpiredReason.EXPIRES_AT


def test_a_link_is_never_valid_at_or_after_the_start() -> None:
    verdict = _judge(event_start_at=NOW)

    assert verdict is LinkVerdict.EXPIRE_EVENT_STARTED
    assert verdict.expired_reason is ExpiredReason.EVENT_STARTED


def test_exhausted_uses_expire_the_link() -> None:
    assert _judge(max_uses=5, uses_count=4) is LinkVerdict.USABLE
    verdict = _judge(max_uses=5, uses_count=5)
    assert verdict is LinkVerdict.EXPIRE_MAX_USES
    assert verdict.expired_reason is ExpiredReason.MAX_USES


def test_the_cancelled_variant_is_an_expired_link_with_the_cancel_reason() -> None:
    assert is_cancelled_variant(PrivateLinkStatus.EXPIRED, ExpiredReason.EVENT_CANCELLED)
    assert not is_cancelled_variant(PrivateLinkStatus.EXPIRED, ExpiredReason.EVENT_STARTED)
    assert not is_cancelled_variant(PrivateLinkStatus.REVOKED, None)
