"""Keys and stored forms of the SMS code state in Redis (auth.md §2.5); `redis_otp_store.py`
describes how they are used."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from app.modules.auth.domain.rules.otp import OtpPurpose, OtpRecord


def otp_record_key(otp_request_id: UUID) -> str:
    return f"auth:otp:{otp_request_id}"


def otp_resend_key(phone_hmac: str) -> str:
    return f"auth:otp:resend:{phone_hmac}"


def otp_number_count_key(phone_hmac: str) -> str:
    return f"auth:otp:count:number:{phone_hmac}"


def otp_device_count_key(instance_hmac: str) -> str:
    return f"auth:otp:count:device:{instance_hmac}"


def otp_number_block_key(phone_hmac: str) -> str:
    return f"auth:otp:block:number:{phone_hmac}"


def otp_device_block_key(instance_hmac: str) -> str:
    return f"auth:otp:block:device:{instance_hmac}"


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)


def to_microseconds(moment: datetime) -> int:
    """Exact integer time of a stored limit value; a sorted-set score holds it without loss."""
    if moment.tzinfo is None:
        raise ValueError("an OTP time needs a time zone")
    return (moment - _EPOCH) // _MICROSECOND


def from_microseconds(value: int | float) -> datetime:
    return _EPOCH + int(value) * _MICROSECOND


def encode_otp_record(record: OtpRecord) -> str:
    return json.dumps(
        {
            "purpose": record.purpose.value,
            "phone": record.phone,
            "user_id": str(record.user_id) if record.user_id is not None else None,
            "code_hash": record.code_hash,
            "attempts_left": record.attempts_left,
            "sent_at": record.sent_at.isoformat(),
        }
    )


def decode_otp_record(otp_request_id: UUID, raw: str | bytes) -> OtpRecord:
    data: dict[str, Any] = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    attempts_left = data["attempts_left"]
    if isinstance(attempts_left, bool) or not isinstance(attempts_left, int):
        raise ValueError("attempts_left is not an integer")
    sent_at = datetime.fromisoformat(str(data["sent_at"]))
    if sent_at.tzinfo is None:
        raise ValueError("sent_at without a time zone")
    user_id = data["user_id"]
    return OtpRecord(
        otp_request_id=otp_request_id,
        purpose=OtpPurpose(data["purpose"]),
        phone=str(data["phone"]),
        user_id=UUID(str(user_id)) if user_id is not None else None,
        code_hash=str(data["code_hash"]),
        attempts_left=attempts_left,
        sent_at=sent_at,
    )
