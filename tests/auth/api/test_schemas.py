"""The verify request's device (story 2-5)."""

import pytest
from pydantic import ValidationError

from app.modules.auth.api.schemas import (
    AuthDeviceInfo,
    AuthStaffPasswordSetupRequest,
    AuthStaffSignInRequest,
)


def test_the_device_refuses_extra_fields() -> None:
    with pytest.raises(ValidationError):
        AuthDeviceInfo.model_validate(
            {"platform": "ios", "device_label": "iPhone", "device_id": "hardware-id"}
        )


def test_the_device_refuses_an_overlong_label() -> None:
    with pytest.raises(ValidationError):
        AuthDeviceInfo.model_validate({"platform": "ios", "device_label": "x" * 129})

    assert AuthDeviceInfo.model_validate({"platform": "ios", "device_label": "x" * 128})


def test_the_staff_sign_in_password_is_limited_to_72_bytes() -> None:
    assert AuthStaffSignInRequest.model_validate({"email": "a@example.com", "password": "x" * 72})
    assert AuthStaffSignInRequest.model_validate({"email": "a@example.com", "password": "é" * 36})
    with pytest.raises(ValidationError):
        AuthStaffSignInRequest.model_validate({"email": "a\x00@example.com", "password": "x"})
    for password in ("", "x" * 73, "é" * 37):
        with pytest.raises(ValidationError):
            AuthStaffSignInRequest.model_validate({"email": "a@example.com", "password": password})


def test_the_staff_password_setup_request_checks_characters_bytes_and_token_length() -> None:
    token = "t" * 32
    assert AuthStaffPasswordSetupRequest.model_validate(
        {"setup_token": token, "password": "x" * 12}
    )
    assert AuthStaffPasswordSetupRequest.model_validate(
        {"setup_token": "t" * 128, "password": "é" * 36}
    )
    invalid = [
        {"setup_token": token, "password": "x" * 11},
        {"setup_token": token, "password": "é" * 37},
        {"setup_token": "t" * 31, "password": "x" * 12},
        {"setup_token": "t" * 129, "password": "x" * 12},
        {"setup_token": token, "password": "x" * 12, "extra": 1},
    ]
    for body in invalid:
        with pytest.raises(ValidationError):
            AuthStaffPasswordSetupRequest.model_validate(body)
