import os
import runpy

import pytest

from tests import mock_environment

_PORT_VARIABLES = ("TEST_POSTGRES_PORT", "TEST_REDIS_PORT")
_DATABASE_VARIABLES = ("TEST_POSTGRES_DB", "TEST_REDIS_DB")


def _load_mock_environment() -> dict[str, str]:
    return runpy.run_path(str(mock_environment.__file__))["MOCK_ENVIRONMENT"]


def test_ports_come_from_test_port_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_POSTGRES_PORT", "55433")
    monkeypatch.setenv("TEST_REDIS_PORT", "56380")

    environment = _load_mock_environment()

    assert environment["POSTGRES_PORT"] == "55433"
    assert environment["REDIS_PORT"] == "56380"


def test_ports_fall_back_to_defaults_when_variables_are_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in _PORT_VARIABLES:
        monkeypatch.delenv(name, raising=False)

    environment = _load_mock_environment()

    assert environment["POSTGRES_PORT"] == "5432"
    assert environment["REDIS_PORT"] == "6379"


def test_ports_fall_back_to_defaults_when_variables_are_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in _PORT_VARIABLES:
        monkeypatch.setenv(name, "")

    environment = _load_mock_environment()

    assert environment["POSTGRES_PORT"] == "5432"
    assert environment["REDIS_PORT"] == "6379"


def test_database_names_come_from_test_database_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEST_POSTGRES_DB", "synthetic_test")
    monkeypatch.setenv("TEST_REDIS_DB", "7")

    environment = _load_mock_environment()

    assert environment["POSTGRES_DB"] == "synthetic_test"
    assert environment["REDIS_DB"] == "7"


@pytest.mark.parametrize("unset_value", [None, ""])
def test_database_names_fall_back_to_the_dedicated_test_stores(
    monkeypatch: pytest.MonkeyPatch,
    unset_value: str | None,
) -> None:
    for name in _DATABASE_VARIABLES:
        if unset_value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, unset_value)

    environment = _load_mock_environment()

    assert environment["POSTGRES_DB"] == "kezin_test"
    assert environment["REDIS_DB"] == "1"


def test_apply_mock_environment_clears_connection_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://other:other@127.0.0.1:5432/other")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6379/9")

    mock_environment.apply_mock_environment()

    assert "DATABASE_URL" not in os.environ
    assert "REDIS_URL" not in os.environ


def test_s3_endpoint_comes_from_the_test_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_S3_ENDPOINT_URL", "http://127.0.0.1:18334")

    environment = _load_mock_environment()

    assert environment["S3_ENDPOINT_URL"] == "http://127.0.0.1:18334"
    assert environment["S3_PUBLIC_ENDPOINT_URL"] == "http://127.0.0.1:18334"


@pytest.mark.parametrize("unset_value", [None, ""])
def test_s3_endpoint_without_a_test_store_points_at_a_closed_port(
    monkeypatch: pytest.MonkeyPatch,
    unset_value: str | None,
) -> None:
    if unset_value is None:
        monkeypatch.delenv("TEST_S3_ENDPOINT_URL", raising=False)
    else:
        monkeypatch.setenv("TEST_S3_ENDPOINT_URL", unset_value)

    environment = _load_mock_environment()

    assert environment["S3_ENDPOINT_URL"] == mock_environment.UNCONFIGURED_S3_ENDPOINT_URL


def test_vendor_providers_are_the_fakes() -> None:
    environment = _load_mock_environment()

    assert environment["SMS_PROVIDER"] == "fake"
    assert environment["PUSH_PROVIDER"] == "fake"
    assert environment["GEOCODING_PROVIDER"] == "fake"
    assert environment["DEV_OTP_CODE"] == "000000"
