"""Stored registration entries and the verify request's device (story 2-5)."""

import json
from typing import Any

import pytest
from pydantic import ValidationError

from app.modules.auth.api.schemas import AuthDeviceInfo
from app.modules.auth.infrastructure.redis._registration_entries import decode_registration

PHONE = "+77010000042"


def _entry(**changes: Any) -> str:
    entry: dict[str, Any] = {
        "provider": "phone",
        "subject": PHONE,
        "phone": PHONE,
        "email": None,
        "verified_at": "2026-11-25T09:00:00+00:00",
    }
    entry.update(changes)
    return json.dumps(entry)


def test_a_well_formed_phone_entry_is_read() -> None:
    registration = decode_registration(_entry())

    assert (registration.provider.value, registration.subject, registration.phone) == (
        "phone",
        PHONE,
        PHONE,
    )


def test_a_provider_entry_without_a_phone_is_read() -> None:
    registration = decode_registration(
        _entry(provider="google", subject="google-sub-1", phone=None, email="a@example.com")
    )

    assert (registration.provider.value, registration.email) == ("google", "a@example.com")


@pytest.mark.parametrize(
    "raw",
    [
        _entry(verified_at="2026-11-25T14:00:00+05:00"),
        _entry(verified_at="2026-11-25T09:00:00"),
        _entry(verified_at=1764061200),
        _entry(subject=""),
        _entry(subject=7),
        _entry(email=["a@example.com"]),
        _entry(provider="facebook"),
        _entry(phone=None),
        _entry(phone="+77010000099"),
        _entry(provider="apple", subject="apple-sub", phone=PHONE),
        json.dumps(["not", "an", "object"]),
        json.dumps({"provider": "phone"}),
        "{not json",
    ],
)
def test_a_malformed_entry_is_refused(raw: str) -> None:
    with pytest.raises((ValueError, KeyError, TypeError)):
        decode_registration(raw)


def test_the_device_refuses_extra_fields() -> None:
    with pytest.raises(ValidationError):
        AuthDeviceInfo.model_validate(
            {"platform": "ios", "device_label": "iPhone", "device_id": "hardware-id"}
        )


def test_the_device_refuses_an_overlong_label() -> None:
    with pytest.raises(ValidationError):
        AuthDeviceInfo.model_validate({"platform": "ios", "device_label": "x" * 129})

    assert AuthDeviceInfo.model_validate({"platform": "ios", "device_label": "x" * 128})
