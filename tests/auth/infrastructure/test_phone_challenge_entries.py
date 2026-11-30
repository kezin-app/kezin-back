from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.modules.auth.domain.rules.phone_challenge import PhoneChallengeRecord
from app.modules.auth.infrastructure.redis._phone_challenge_entries import (
    decode_phone_challenge,
    encode_phone_challenge,
    phone_challenge_key,
)

RECORD = PhoneChallengeRecord(
    challenge_id=uuid4(),
    user_id=uuid4(),
    code_hash="a" * 64,
    attempts_left=3,
    sent_at=datetime(2026, 11, 29, 9, 0, tzinfo=UTC),
)


def test_the_key_is_the_contract_key() -> None:
    assert phone_challenge_key(RECORD.challenge_id) == f"auth:phone_challenge:{RECORD.challenge_id}"


def test_a_record_survives_the_round_trip() -> None:
    raw = encode_phone_challenge(RECORD)

    assert decode_phone_challenge(RECORD.challenge_id, raw) == RECORD
    assert decode_phone_challenge(RECORD.challenge_id, raw.encode()) == RECORD


def test_the_stored_form_has_no_clear_code_and_only_the_contract_fields() -> None:
    import json

    assert set(json.loads(encode_phone_challenge(RECORD))) == {
        "user_id",
        "code_hash",
        "attempts_left",
        "sent_at",
    }


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        '{"user_id": "x"}',
        '{"user_id": "' + str(uuid4()) + '", "code_hash": "h", "attempts_left": true, '
        '"sent_at": "2026-11-29T09:00:00+00:00"}',
        '{"user_id": "' + str(uuid4()) + '", "code_hash": "h", "attempts_left": 2, '
        '"sent_at": "2026-11-29T09:00:00"}',
    ],
)
def test_a_damaged_entry_is_refused(raw: str) -> None:
    with pytest.raises((ValueError, KeyError, TypeError)):
        decode_phone_challenge(RECORD.challenge_id, raw)
