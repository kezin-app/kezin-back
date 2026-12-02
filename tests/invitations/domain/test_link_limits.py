from datetime import UTC, datetime, timedelta

import pytest

from app.modules.invitations.domain.exceptions import (
    EventAlreadyStartedError,
    EventNotInvitableError,
    PrivateLinkExpiryInvalidError,
    PrivateLinkMaxUsesBelowUsesError,
)
from app.modules.invitations.domain.rules.link_limits import (
    ensure_event_invitable,
    valid_until,
    validate_expiry,
    validate_max_uses,
)

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
START = NOW + timedelta(days=3)


@pytest.mark.parametrize("state", ["draft", "under_review", "hidden", "cancelled", "completed"])
def test_only_a_published_event_is_invitable(state: str) -> None:
    with pytest.raises(EventNotInvitableError):
        ensure_event_invitable(event_state=state, event_start_at=START, now=NOW)


def test_a_started_event_is_not_invitable() -> None:
    with pytest.raises(EventAlreadyStartedError):
        ensure_event_invitable(event_state="published", event_start_at=NOW, now=NOW)
    ensure_event_invitable(event_state="published", event_start_at=START, now=NOW)


@pytest.mark.parametrize("expires_at", [NOW, NOW - timedelta(hours=1), START, START + timedelta(1)])
def test_an_expiry_outside_now_and_start_is_refused(expires_at: datetime) -> None:
    with pytest.raises(PrivateLinkExpiryInvalidError):
        validate_expiry(expires_at=expires_at, event_start_at=START, now=NOW)


def test_no_expiry_or_one_inside_the_window_is_accepted() -> None:
    validate_expiry(expires_at=None, event_start_at=START, now=NOW)
    validate_expiry(expires_at=NOW + timedelta(hours=1), event_start_at=START, now=NOW)


def test_max_uses_cannot_go_below_the_counted_uses() -> None:
    with pytest.raises(PrivateLinkMaxUsesBelowUsesError):
        validate_max_uses(max_uses=2, uses_count=3)
    validate_max_uses(max_uses=3, uses_count=3)
    validate_max_uses(max_uses=None, uses_count=3)


def test_valid_until_is_the_earlier_of_expiry_and_start() -> None:
    assert valid_until(expires_at=None, event_start_at=START) == START
    early = NOW + timedelta(hours=1)
    assert valid_until(expires_at=early, event_start_at=START) == early
