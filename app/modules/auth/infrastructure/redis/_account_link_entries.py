"""Key and stored form of an account-link token in Redis (auth.md §2.5; BRQ-01 A12);
`redis_account_link_store.py` describes how they are used."""

import json
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from app.modules.auth.domain.rules.account_link import PendingAccountLink
from app.modules.auth.domain.rules.otp import is_e164_phone


def link_key(token_hash: str) -> str:
    return f"auth:link:{token_hash}"


def encode_link(link: PendingAccountLink) -> str:
    return json.dumps(
        {
            "from_user_id": str(link.from_user_id),
            "to_user_id": str(link.to_user_id),
            "phone": link.phone,
            "issued_at": link.issued_at.isoformat(),
        }
    )


def _user_id(value: object) -> UUID:
    if not isinstance(value, str):
        raise ValueError("a user id is not a string")
    return UUID(value)


def decode_link(raw: str | bytes) -> PendingAccountLink:
    """Read a stored entry; anything that does not describe one link raises."""
    data: dict[str, Any] = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    if not isinstance(data, dict):
        raise ValueError("a link entry is not an object")
    from_user_id = _user_id(data["from_user_id"])
    to_user_id = _user_id(data["to_user_id"])
    if from_user_id == to_user_id:
        raise ValueError("a link joins an account to itself")
    phone = data["phone"]
    if not isinstance(phone, str) or not is_e164_phone(phone):
        raise ValueError("phone is not an E.164 number")
    issued_raw = data["issued_at"]
    if not isinstance(issued_raw, str):
        raise ValueError("issued_at is not a string")
    issued_at = datetime.fromisoformat(issued_raw)
    if issued_at.utcoffset() != timedelta(0):
        raise ValueError("issued_at is not in UTC")
    return PendingAccountLink(
        from_user_id=from_user_id, to_user_id=to_user_id, phone=phone, issued_at=issued_at
    )
