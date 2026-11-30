from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.modules.auth.domain.rules.phone_challenge import (
    PHONE_CHALLENGE_ATTEMPTS,
    PHONE_CHALLENGE_TTL,
    ChallengeAttemptOutcome,
    PhoneChallengeRecord,
    decide_challenge_attempt,
)

SENT = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


def _record(attempts_left: int = PHONE_CHALLENGE_ATTEMPTS) -> PhoneChallengeRecord:
    return PhoneChallengeRecord(
        challenge_id=uuid4(),
        user_id=uuid4(),
        code_hash="hash-of-123456",
        attempts_left=attempts_left,
        sent_at=SENT,
    )


def _matches(code_hash: str) -> bool:
    return code_hash == "hash-of-123456"


def _wrong(code_hash: str) -> bool:
    return False


def test_a_challenge_lives_30_minutes_and_allows_5_attempts() -> None:
    assert PHONE_CHALLENGE_TTL == timedelta(minutes=30)
    assert PHONE_CHALLENGE_ATTEMPTS == 5
    assert _record().expires_at == SENT + timedelta(minutes=30)


def test_an_unknown_challenge_is_not_found() -> None:
    decision = decide_challenge_attempt(None, code_matches=_matches, now=SENT)

    assert decision.outcome is ChallengeAttemptOutcome.NOT_FOUND
    assert not decision.deletes_record


def test_a_matching_code_spends_the_challenge() -> None:
    decision = decide_challenge_attempt(_record(), code_matches=_matches, now=SENT)

    assert decision.outcome is ChallengeAttemptOutcome.VERIFIED
    assert decision.deletes_record


def test_a_wrong_code_spends_one_attempt_and_keeps_the_record() -> None:
    record = _record()
    decision = decide_challenge_attempt(record, code_matches=_wrong, now=SENT)

    assert decision.outcome is ChallengeAttemptOutcome.INVALID
    assert decision.replacement is not None
    assert decision.replacement.attempts_left == 4
    assert decision.replacement.sent_at == record.sent_at
    assert not decision.deletes_record


def test_the_fifth_wrong_code_spends_the_challenge() -> None:
    decision = decide_challenge_attempt(_record(1), code_matches=_wrong, now=SENT)

    assert decision.outcome is ChallengeAttemptOutcome.EXHAUSTED
    assert decision.deletes_record


def test_the_last_attempt_still_accepts_the_right_code() -> None:
    decision = decide_challenge_attempt(_record(1), code_matches=_matches, now=SENT)

    assert decision.outcome is ChallengeAttemptOutcome.VERIFIED


def test_a_record_past_30_minutes_is_expired_even_with_the_right_code() -> None:
    record = _record()
    decision = decide_challenge_attempt(record, code_matches=_matches, now=record.expires_at)

    assert decision.outcome is ChallengeAttemptOutcome.EXPIRED
    assert decision.deletes_record


def test_the_last_second_before_expiry_is_still_valid() -> None:
    record = _record()
    decision = decide_challenge_attempt(
        record, code_matches=_matches, now=record.expires_at - timedelta(seconds=1)
    )

    assert decision.outcome is ChallengeAttemptOutcome.VERIFIED


def test_a_stored_record_without_attempts_is_never_a_free_try() -> None:
    decision = decide_challenge_attempt(_record(0), code_matches=_matches, now=SENT)

    assert decision.outcome is ChallengeAttemptOutcome.EXHAUSTED
