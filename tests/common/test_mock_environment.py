import os
import runpy

import pytest

from tests import mock_environment

_PORT_VARIABLES = ("TEST_POSTGRES_PORT", "TEST_REDIS_PORT")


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


def test_apply_mock_environment_clears_connection_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://other:other@127.0.0.1:5432/other")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6379/9")

    mock_environment.apply_mock_environment()

    assert "DATABASE_URL" not in os.environ
    assert "REDIS_URL" not in os.environ
