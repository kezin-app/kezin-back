"""Key and stored form of a phone challenge in Redis (auth.md §2.5); `redis_phone_challenge_store.py`
describes how they are used."""

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from app.modules.auth.domain.rules.phone_challenge import PhoneChallengeRecord


def phone_challenge_key(challenge_id: UUID) -> str:
    return f"auth:phone_challenge:{challenge_id}"


def encode_phone_challenge(record: PhoneChallengeRecord) -> str:
    return json.dumps(
        {
            "user_id": str(record.user_id),
            "code_hash": record.code_hash,
            "attempts_left": record.attempts_left,
            "sent_at": record.sent_at.isoformat(),
        }
    )


def decode_phone_challenge(challenge_id: UUID, raw: str | bytes) -> PhoneChallengeRecord:
    data: dict[str, Any] = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    attempts_left = data["attempts_left"]
    if isinstance(attempts_left, bool) or not isinstance(attempts_left, int):
        raise ValueError("attempts_left is not an integer")
    sent_at = datetime.fromisoformat(str(data["sent_at"]))
    if sent_at.tzinfo is None:
        raise ValueError("sent_at without a time zone")
    return PhoneChallengeRecord(
        challenge_id=challenge_id,
        user_id=UUID(str(data["user_id"])),
        code_hash=str(data["code_hash"]),
        attempts_left=attempts_left,
        sent_at=sent_at,
    )
