"""SMS code rules: the request limits at their exact boundaries with a fixed clock
(BRQ-01 R7, R8, A11), the code attempts (BRQ-01 A8, A9, R7; auth.md §2.5) and the masked phone."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.auth.domain.rules.otp import (
    OTP_TTL,
    OtpAttemptOutcome,
    OtpLimitDecision,
    OtpLimitState,
    OtpPurpose,
    OtpRecord,
    OtpRefusal,
    decide_code_attempt,
    decide_code_request,
    is_e164_phone,
    phone_last4,
    phone_tail,
)

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
SENT_AT = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
CODE_HASH = "a" * 64
PHONE = "+77010000042"


def _state(
    *,
    device_blocked_until: datetime | None = None,
    number_blocked_until: datetime | None = None,
    last_sent_at: datetime | None = None,
    number_sent_at: tuple[datetime, ...] = (),
    device_requested_at: tuple[datetime, ...] = (),
) -> OtpLimitState:
    return OtpLimitState(
        device_blocked_until=device_blocked_until,
        number_blocked_until=number_blocked_until,
        last_sent_at=last_sent_at,
        number_sent_at=number_sent_at,
        device_requested_at=device_requested_at,
    )


def _minutes_ago(*minutes: int) -> tuple[datetime, ...]:
    return tuple(NOW - timedelta(minutes=value) for value in minutes)


def test_a_first_request_is_accepted() -> None:
    decision = decide_code_request(_state(), NOW)

    assert decision == OtpLimitDecision(None)
    assert decision.accepted


@pytest.mark.parametrize(
    ("seconds_since_last", "accepted"),
    [(0, False), (30, False), (59, False), (60, True), (61, True)],
)
def test_resend_is_allowed_from_sixty_seconds(seconds_since_last: int, accepted: bool) -> None:
    sent_at = NOW - timedelta(seconds=seconds_since_last)

    decision = decide_code_request(_state(last_sent_at=sent_at, number_sent_at=(sent_at,)), NOW)

    assert decision.accepted is accepted
    if not accepted:
        assert decision.refusal is OtpRefusal.RESEND_TOO_EARLY
        assert decision.retry_at == sent_at + timedelta(seconds=60)
        assert decision.block_number_until is None
        assert decision.block_device_until is None


def test_a_fifth_code_in_the_hour_is_accepted() -> None:
    decision = decide_code_request(_state(number_sent_at=_minutes_ago(50, 40, 30, 20)), NOW)

    assert decision.accepted


def test_a_sixth_code_in_the_hour_blocks_the_number_for_an_hour() -> None:
    decision = decide_code_request(_state(number_sent_at=_minutes_ago(50, 40, 30, 20, 10)), NOW)

    assert decision.refusal is OtpRefusal.NUMBER_LIMIT_REACHED
    assert decision.retry_at == NOW + timedelta(hours=1)
    assert decision.block_number_until == NOW + timedelta(hours=1)
    assert decision.block_device_until is None


def test_a_code_exactly_one_hour_old_has_left_the_rolling_window() -> None:
    decision = decide_code_request(_state(number_sent_at=_minutes_ago(60, 40, 30, 20, 10)), NOW)

    assert decision.accepted


def test_a_code_one_second_inside_the_window_still_counts() -> None:
    sent = (NOW - timedelta(minutes=59, seconds=59), *_minutes_ago(40, 30, 20, 10))

    decision = decide_code_request(_state(number_sent_at=sent), NOW)

    assert decision.refusal is OtpRefusal.NUMBER_LIMIT_REACHED


def test_a_tenth_device_request_in_the_hour_is_accepted() -> None:
    decision = decide_code_request(
        _state(device_requested_at=_minutes_ago(*range(55, 10, -5))), NOW
    )

    assert len(_minutes_ago(*range(55, 10, -5))) == 9
    assert decision.accepted


def test_an_eleventh_device_request_in_the_hour_blocks_the_device_for_an_hour() -> None:
    decision = decide_code_request(_state(device_requested_at=_minutes_ago(*range(55, 5, -5))), NOW)

    assert len(_minutes_ago(*range(55, 5, -5))) == 10
    assert decision.refusal is OtpRefusal.DEVICE_LIMIT_REACHED
    assert decision.retry_at == NOW + timedelta(hours=1)
    assert decision.block_device_until == NOW + timedelta(hours=1)
    assert decision.block_number_until is None


def test_a_blocked_number_is_refused_until_the_block_ends() -> None:
    blocked_until = NOW + timedelta(minutes=17)

    refused = decide_code_request(_state(number_blocked_until=blocked_until), NOW)
    at_the_end = decide_code_request(_state(number_blocked_until=blocked_until), blocked_until)

    assert refused == OtpLimitDecision(OtpRefusal.NUMBER_LIMIT_REACHED, blocked_until)
    assert at_the_end.accepted


def test_a_blocked_device_is_refused_until_the_block_ends() -> None:
    blocked_until = NOW + timedelta(minutes=3)

    refused = decide_code_request(_state(device_blocked_until=blocked_until), NOW)
    at_the_end = decide_code_request(_state(device_blocked_until=blocked_until), blocked_until)

    assert refused == OtpLimitDecision(OtpRefusal.DEVICE_LIMIT_REACHED, blocked_until)
    assert at_the_end.accepted


def test_checks_run_in_order_device_block_number_block_resend_number_device() -> None:
    full_number = _minutes_ago(50, 40, 30, 20, 10)
    full_device = _minutes_ago(*range(55, 5, -5))
    everything = _state(
        device_blocked_until=NOW + timedelta(minutes=5),
        number_blocked_until=NOW + timedelta(minutes=6),
        last_sent_at=NOW - timedelta(seconds=10),
        number_sent_at=full_number,
        device_requested_at=full_device,
    )

    assert decide_code_request(everything, NOW).retry_at == NOW + timedelta(minutes=5)
    without_device_block = _state(
        number_blocked_until=NOW + timedelta(minutes=6),
        last_sent_at=NOW - timedelta(seconds=10),
        number_sent_at=full_number,
        device_requested_at=full_device,
    )
    assert decide_code_request(without_device_block, NOW) == OtpLimitDecision(
        OtpRefusal.NUMBER_LIMIT_REACHED, NOW + timedelta(minutes=6)
    )
    without_blocks = _state(
        last_sent_at=NOW - timedelta(seconds=10),
        number_sent_at=full_number,
        device_requested_at=full_device,
    )
    assert decide_code_request(without_blocks, NOW).refusal is OtpRefusal.RESEND_TOO_EARLY
    counts_only = _state(number_sent_at=full_number, device_requested_at=full_device)
    assert decide_code_request(counts_only, NOW).refusal is OtpRefusal.NUMBER_LIMIT_REACHED


@pytest.mark.parametrize(
    ("phone", "valid"),
    [
        ("+77011234567", True),
        ("+12025550123", True),
        ("+4930123456", True),
        ("+123456789012345", True),
        ("87011234567", False),
        ("+07011234567", False),
        ("+7701123", False),
        ("+1234567890123456", False),
        (" +77011234567", False),
        ("+7 701 123 45 67", False),
        ("+77011234567\n", False),
        ("", False),
        ("+٧٧٠١١٢٣٤٥٦٧", False),
    ],
)
def test_any_e164_number_is_accepted_and_nothing_else(phone: str, valid: bool) -> None:
    assert is_e164_phone(phone) is valid


def test_only_the_last_four_digits_of_a_phone_reach_logs() -> None:
    assert phone_tail("+77011234567") == "…4567"


def _record(*, attempts_left: int = 3, purpose: OtpPurpose = OtpPurpose.SIGN_IN) -> OtpRecord:
    return OtpRecord(
        otp_request_id=uuid4(),
        purpose=purpose,
        phone="+77010000042",
        user_id=None,
        code_hash=CODE_HASH,
        attempts_left=attempts_left,
        sent_at=SENT_AT,
    )


def _matches(code_hash: str) -> bool:
    return code_hash == CODE_HASH


def _wrong(_code_hash: str) -> bool:
    return False


def _never_called(_code_hash: str) -> bool:
    raise AssertionError("the code must not be compared")


def test_a_matching_code_is_verified_and_deletes_the_record() -> None:
    record = _record()

    decision = decide_code_attempt(
        record, purpose=OtpPurpose.SIGN_IN, code_matches=_matches, now=SENT_AT
    )

    assert decision.outcome is OtpAttemptOutcome.VERIFIED
    assert decision.record == record
    assert decision.deletes_record
    assert decision.replacement is None


@pytest.mark.parametrize(("attempts_left", "remaining"), [(3, 2), (2, 1)])
def test_a_wrong_code_spends_one_attempt(attempts_left: int, remaining: int) -> None:
    record = _record(attempts_left=attempts_left)

    decision = decide_code_attempt(
        record, purpose=OtpPurpose.SIGN_IN, code_matches=_wrong, now=SENT_AT
    )

    assert decision.outcome is OtpAttemptOutcome.INVALID
    assert decision.attempts_left == remaining
    assert decision.replacement is not None
    assert decision.replacement.attempts_left == remaining
    assert decision.replacement.code_hash == record.code_hash
    assert not decision.deletes_record


def test_the_third_wrong_code_invalidates_the_record() -> None:
    decision = decide_code_attempt(
        _record(attempts_left=1), purpose=OtpPurpose.SIGN_IN, code_matches=_wrong, now=SENT_AT
    )

    assert decision.outcome is OtpAttemptOutcome.INVALIDATED
    assert decision.deletes_record
    assert decision.attempts_left is None


def test_a_record_without_attempts_is_invalidated_without_a_comparison() -> None:
    decision = decide_code_attempt(
        _record(attempts_left=0),
        purpose=OtpPurpose.SIGN_IN,
        code_matches=_never_called,
        now=SENT_AT,
    )

    assert decision.outcome is OtpAttemptOutcome.INVALIDATED


@pytest.mark.parametrize("age", [OTP_TTL, OTP_TTL + timedelta(seconds=1)])
def test_a_code_of_five_minutes_or_older_is_expired_without_spending_an_attempt(
    age: timedelta,
) -> None:
    decision = decide_code_attempt(
        _record(), purpose=OtpPurpose.SIGN_IN, code_matches=_never_called, now=SENT_AT + age
    )

    assert decision.outcome is OtpAttemptOutcome.EXPIRED
    assert decision.deletes_record


def test_a_code_just_before_five_minutes_is_still_checked() -> None:
    decision = decide_code_attempt(
        _record(),
        purpose=OtpPurpose.SIGN_IN,
        code_matches=_matches,
        now=SENT_AT + OTP_TTL - timedelta(microseconds=1),
    )

    assert decision.outcome is OtpAttemptOutcome.VERIFIED


def test_a_missing_record_is_not_found() -> None:
    decision = decide_code_attempt(
        None, purpose=OtpPurpose.SIGN_IN, code_matches=_never_called, now=SENT_AT
    )

    assert decision.outcome is OtpAttemptOutcome.NOT_FOUND
    assert not decision.deletes_record


def test_a_record_of_another_purpose_is_not_found_and_kept() -> None:
    decision = decide_code_attempt(
        _record(purpose=OtpPurpose.VERIFY_PHONE),
        purpose=OtpPurpose.SIGN_IN,
        code_matches=_never_called,
        now=SENT_AT,
    )

    assert decision.outcome is OtpAttemptOutcome.NOT_FOUND
    assert not decision.deletes_record
    assert decision.replacement is None


def test_a_verify_phone_record_is_redeemed_only_by_its_owner() -> None:
    owner = uuid4()
    record = replace(_record(purpose=OtpPurpose.VERIFY_PHONE), user_id=owner)

    for presented_by in (None, uuid4()):
        decision = decide_code_attempt(
            record,
            purpose=OtpPurpose.VERIFY_PHONE,
            code_matches=_matches,
            now=SENT_AT,
            owner=presented_by,
        )
        assert decision.outcome is OtpAttemptOutcome.NOT_FOUND
        assert not decision.deletes_record

    decision = decide_code_attempt(
        record, purpose=OtpPurpose.VERIFY_PHONE, code_matches=_matches, now=SENT_AT, owner=owner
    )
    assert decision.outcome is OtpAttemptOutcome.VERIFIED


def test_the_masked_phone_is_its_last_four_digits() -> None:
    assert phone_last4(PHONE) == "0042"
