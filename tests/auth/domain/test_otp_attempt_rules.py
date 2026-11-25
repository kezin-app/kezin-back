"""Code attempt rules (BRQ-01 A8, A9, R7; auth.md §2.5)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.auth.domain.rules.otp import (
    OTP_TTL,
    OtpAttemptOutcome,
    OtpPurpose,
    OtpRecord,
    decide_code_attempt,
)

SENT_AT = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
CODE_HASH = "a" * 64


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
