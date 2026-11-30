import asyncio
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.common.contracts.phone_challenge import PhoneChallengeExpired
from app.modules.auth.application.use_cases.verify_phone_challenge import (
    VerifyPhoneChallengeUseCase,
)
from app.modules.auth.domain.rules.phone_challenge import PhoneChallengeRecord
from app.modules.auth.infrastructure.integrations.hmac_otp_code_hasher import HmacOtpCodeHasher
from tests.auth.fakes import InMemoryPhoneChallengeStore

SENT = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)
HASHER = HmacOtpCodeHasher("synthetic-hmac-key-of-at-least-32-bytes")


def _world(now: datetime = SENT):  # type: ignore[no-untyped-def]
    store = InMemoryPhoneChallengeStore()
    record = PhoneChallengeRecord(
        challenge_id=uuid4(),
        user_id=uuid4(),
        code_hash=HASHER.hash("246810"),
        attempts_left=5,
        sent_at=SENT,
    )
    store.records[record.challenge_id] = record
    use_case = VerifyPhoneChallengeUseCase(store, HASHER, clock=lambda: now)
    return store, record, use_case


def test_the_right_code_is_true_and_spends_the_challenge() -> None:
    store, record, use_case = _world()

    assert asyncio.run(use_case.execute(record.challenge_id, "246810")) is True
    assert store.records == {}
    with pytest.raises(PhoneChallengeExpired):
        asyncio.run(use_case.execute(record.challenge_id, "246810"))


def test_a_wrong_code_is_false_and_spends_one_attempt() -> None:
    store, record, use_case = _world()

    assert asyncio.run(use_case.execute(record.challenge_id, "000000")) is False
    assert store.records[record.challenge_id].attempts_left == 4
    assert asyncio.run(use_case.execute(record.challenge_id, "246810")) is True


def test_the_fifth_wrong_code_spends_the_challenge_for_good(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store, record, use_case = _world()

    with caplog.at_level(logging.WARNING):
        results = [asyncio.run(use_case.execute(record.challenge_id, "000000")) for _ in range(5)]

    assert results == [False] * 5
    assert store.records == {}
    with pytest.raises(PhoneChallengeExpired):
        asyncio.run(use_case.execute(record.challenge_id, "246810"))
    assert "246810" not in caplog.text and "000000" not in caplog.text


def test_a_challenge_past_30_minutes_is_expired() -> None:
    _, record, use_case = _world(SENT + timedelta(minutes=30))

    with pytest.raises(PhoneChallengeExpired):
        asyncio.run(use_case.execute(record.challenge_id, "246810"))


def test_an_unknown_challenge_is_expired() -> None:
    _, record, use_case = _world()

    with pytest.raises(PhoneChallengeExpired):
        asyncio.run(use_case.execute(replace(record, challenge_id=uuid4()).challenge_id, "246810"))
