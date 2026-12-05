from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from app.modules.notifications.domain.enums import AttemptStatus as A
from app.modules.notifications.domain.enums import DeliveryStatus as D
from app.modules.notifications.domain.enums import NotDeliveredReason as R
from app.modules.notifications.domain.rules.delivery import (
    MAX_ATTEMPTS,
    DeliveryOutcome,
    dispatch_queueing_lock,
    next_attempt_at,
    outcome_of_attempts,
    outcome_without_device,
)

FIRST_TRY = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


@pytest.mark.parametrize(("attempts", "minutes"), [(1, 1), (2, 4), (3, 10)])
def test_retries_follow_one_four_ten_minutes_from_the_first_try(
    attempts: int, minutes: int
) -> None:
    assert next_attempt_at(FIRST_TRY, attempts) == FIRST_TRY + timedelta(minutes=minutes)


def test_the_fourth_failed_attempt_is_abandoned() -> None:
    assert MAX_ATTEMPTS == 4
    assert next_attempt_at(FIRST_TRY, 4) is None
    assert next_attempt_at(FIRST_TRY, 0) is None


def test_every_retry_is_within_fifteen_minutes_of_the_first_try() -> None:
    last = next_attempt_at(FIRST_TRY, 3)
    assert last is not None and last - FIRST_TRY <= timedelta(minutes=15)


def test_without_a_usable_device_the_reason_tells_no_token_from_permission_off() -> None:
    assert outcome_without_device(has_tokens=False) == DeliveryOutcome(D.NOT_DELIVERED, R.NO_TOKEN)
    assert outcome_without_device(has_tokens=True) == DeliveryOutcome(
        D.NOT_DELIVERED, R.PERMISSION_OFF
    )


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ([A.SENT, A.FAILED], DeliveryOutcome(D.DELIVERED)),
        ([A.ABANDONED, A.SENT], DeliveryOutcome(D.DELIVERED)),
        ([A.FAILED, A.ABANDONED], DeliveryOutcome(D.SENDING)),
        ([A.ABANDONED, A.ABANDONED], DeliveryOutcome(D.NOT_DELIVERED, R.RETRIES_EXHAUSTED)),
        ([], DeliveryOutcome(D.NOT_DELIVERED, R.INVALID_TOKEN)),
    ],
)
def test_the_notification_state_follows_its_deliveries(
    statuses: list[A], expected: DeliveryOutcome
) -> None:
    assert outcome_of_attempts(statuses) == expected


def test_the_dispatch_lock_names_the_job_the_notification_and_its_version() -> None:
    notification_id = UUID("00000000-0000-4000-8000-000000000001")
    first = dispatch_queueing_lock(notification_id, FIRST_TRY)
    merged = dispatch_queueing_lock(notification_id, FIRST_TRY + timedelta(seconds=30))

    assert first.startswith(f"notifications.dispatch:{notification_id}:")
    assert first != merged
