"""Key and stored form of a registration token in Redis (auth.md §2.5; Q-E2-1);
`redis_registration_token_store.py` describes how they are used."""

import json
from datetime import datetime, timedelta
from typing import Any

from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.rules.registration import PendingRegistration


def registration_key(token_hash: str) -> str:
    return f"auth:registration:{token_hash}"


def encode_registration(registration: PendingRegistration) -> str:
    return json.dumps(
        {
            "provider": registration.provider.value,
            "subject": registration.subject,
            "phone": registration.phone,
            "email": registration.email,
            "verified_at": registration.verified_at.isoformat(),
        }
    )


def _optional_text(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("an optional text field is not a string")
    return value


def decode_registration(raw: str | bytes) -> PendingRegistration:
    """Read a stored entry; anything that does not describe one verified identity raises."""
    data: dict[str, Any] = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    if not isinstance(data, dict):
        raise ValueError("a registration entry is not an object")
    provider = AuthIdentityProvider(data["provider"])
    subject = data["subject"]
    if not isinstance(subject, str) or not subject:
        raise ValueError("subject is not a non-empty string")
    verified_raw = data["verified_at"]
    if not isinstance(verified_raw, str):
        raise ValueError("verified_at is not a string")
    verified_at = datetime.fromisoformat(verified_raw)
    if verified_at.utcoffset() != timedelta(0):
        raise ValueError("verified_at is not in UTC")
    phone = _optional_text(data["phone"])
    if provider is AuthIdentityProvider.PHONE:
        if phone != subject:
            raise ValueError("a phone identity's phone differs from its subject")
    elif phone is not None:
        raise ValueError("a provider identity carries a phone")
    return PendingRegistration(
        provider=provider,
        subject=subject,
        phone=phone,
        email=_optional_text(data["email"]),
        verified_at=verified_at,
    )
