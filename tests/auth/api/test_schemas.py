"""The verify request's device (story 2-5)."""

import pytest
from pydantic import ValidationError

from app.modules.auth.api.schemas import AuthDeviceInfo


def test_the_device_refuses_extra_fields() -> None:
    with pytest.raises(ValidationError):
        AuthDeviceInfo.model_validate(
            {"platform": "ios", "device_label": "iPhone", "device_id": "hardware-id"}
        )


def test_the_device_refuses_an_overlong_label() -> None:
    with pytest.raises(ValidationError):
        AuthDeviceInfo.model_validate({"platform": "ios", "device_label": "x" * 129})

    assert AuthDeviceInfo.model_validate({"platform": "ios", "device_label": "x" * 128})
