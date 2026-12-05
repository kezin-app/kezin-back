import base64
import os

import pytest

from app.core.config import IntegrationSettingsError, parse_notifications_token_keys

KEY_1 = os.urandom(32)
KEY_2 = os.urandom(32)


def _entry(kid: str, key: bytes) -> str:
    return f"{kid}:{base64.b64encode(key).decode()}"


@pytest.mark.parametrize("environment", ["development", "test"])
def test_an_empty_key_uses_the_development_key_in_development_and_test(environment: str) -> None:
    [(kid, key)] = parse_notifications_token_keys("", environment)

    assert kid == "dev"
    assert len(key) == 32


def test_an_empty_key_is_refused_outside_development_and_test() -> None:
    with pytest.raises(IntegrationSettingsError):
        parse_notifications_token_keys("  ", "production")


def test_keys_parse_in_order_the_first_one_encrypting() -> None:
    keys = parse_notifications_token_keys(
        f"{_entry('k2', KEY_2)}, {_entry('k1', KEY_1)}", "production"
    )

    assert keys == (("k2", KEY_2), ("k1", KEY_1))


@pytest.mark.parametrize(
    "value",
    [
        "no-separator",
        pytest.param(_entry("k1", os.urandom(16)), id="k1-short-key"),
        "k1:not-base64!!",
        pytest.param(_entry("bad:id", KEY_1), id="separator-in-id"),
        pytest.param(_entry("", KEY_1), id="empty-id"),
        pytest.param(f"{_entry('k1', KEY_1)},{_entry('k1', KEY_2)}", id="duplicate-id"),
    ],
)
def test_malformed_keys_are_refused(value: str) -> None:
    with pytest.raises(IntegrationSettingsError):
        parse_notifications_token_keys(value, "production")
