import asyncio
import logging
from collections.abc import Generator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.common.responses.error_response import ErrorResponse
from app.core import health
from app.core.config import get_settings
from app.main import create_app

SENSITIVE_CONNECTION_TEXT = "postgresql://synthetic-user:synthetic-password@synthetic-host:5432/db"
SENSITIVE_S3_TEXT = "aws_secret_access_key=synthetic-secret"
ENGLISH = {"Accept-Language": "en"}


class FakeConnection:
    def __init__(self, engine: FakeEngine) -> None:
        self._engine = engine

    async def __aenter__(self) -> FakeConnection:
        await self._engine.simulate_dependency()
        return self

    async def __aexit__(self, *_exc_info: object) -> None:
        return None

    async def execute(self, _statement: Any) -> None:
        self._engine.executed_statements += 1


class FakeDependency:
    def __init__(self, *, error: Exception | None = None, delay_seconds: float = 0) -> None:
        self._error = error
        self._delay_seconds = delay_seconds
        self.calls = 0

    async def simulate_dependency(self) -> None:
        self.calls += 1
        if self._delay_seconds:
            await asyncio.sleep(self._delay_seconds)
        if self._error is not None:
            raise self._error


class FakeEngine(FakeDependency):
    def __init__(self, *, error: Exception | None = None, delay_seconds: float = 0) -> None:
        super().__init__(error=error, delay_seconds=delay_seconds)
        self.executed_statements = 0

    def connect(self) -> FakeConnection:
        return FakeConnection(self)


class FakeRedis(FakeDependency):
    async def ping(self) -> bool:
        await self.simulate_dependency()
        return True


class FakeStorage(FakeDependency):
    async def check_bucket(self) -> None:
        await self.simulate_dependency()


class LogCollector(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def messages(self, logger_name: str) -> list[str]:
        return [record.getMessage() for record in self.records if record.name == logger_name]


@pytest.fixture()
def application_logs() -> Generator[LogCollector]:
    collector = LogCollector()
    loggers = [
        logging.getLogger("app.core.health"),
        logging.getLogger("app.common.exceptions.handlers"),
    ]
    for logger in loggers:
        logger.addHandler(collector)
    try:
        yield collector
    finally:
        for logger in loggers:
            logger.removeHandler(collector)


def _application(
    engine: FakeEngine,
    redis: FakeRedis,
    storage: FakeStorage | None = None,
) -> FastAPI:
    application = create_app()
    application.state.engine = engine
    application.state.redis = redis
    application.state.object_storage = storage or FakeStorage()
    return application


def test_health_endpoint_returns_status_without_touching_dependencies() -> None:
    engine = FakeEngine(error=ConnectionRefusedError())
    redis = FakeRedis(error=ConnectionRefusedError())
    storage = FakeStorage(error=ConnectionRefusedError())

    response = TestClient(_application(engine, redis, storage)).get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": get_settings().health_status,
        "environment": get_settings().environment,
    }
    assert engine.calls == 0
    assert redis.calls == 0
    assert storage.calls == 0


def test_readiness_reports_ready_when_postgres_redis_and_s3_answer() -> None:
    engine = FakeEngine()
    redis = FakeRedis()
    storage = FakeStorage()

    response = TestClient(_application(engine, redis, storage)).get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"postgres": "ok", "redis": "ok", "s3": "ok"},
    }
    assert engine.executed_statements == 1
    assert redis.calls == 1
    assert storage.calls == 1


@pytest.mark.parametrize(
    ("engine", "redis", "storage", "failed_dependency", "cause"),
    [
        (
            FakeEngine(error=ConnectionRefusedError(SENSITIVE_CONNECTION_TEXT)),
            FakeRedis(),
            FakeStorage(),
            "postgres",
            "ConnectionRefusedError",
        ),
        (
            FakeEngine(),
            FakeRedis(error=ConnectionError(SENSITIVE_CONNECTION_TEXT)),
            FakeStorage(),
            "redis",
            "ConnectionError",
        ),
        (
            FakeEngine(),
            FakeRedis(),
            FakeStorage(error=ConnectionRefusedError(SENSITIVE_S3_TEXT)),
            "s3",
            "ConnectionRefusedError",
        ),
    ],
)
def test_readiness_fails_closed_when_a_dependency_is_unreachable(
    application_logs: LogCollector,
    engine: FakeEngine,
    redis: FakeRedis,
    storage: FakeStorage,
    failed_dependency: str,
    cause: str,
) -> None:
    response = TestClient(_application(engine, redis, storage)).get(
        "/health/ready",
        headers=ENGLISH,
    )

    body = ErrorResponse.model_validate(response.json())
    readiness_warnings = application_logs.messages("app.core.health")
    boundary_logs = application_logs.messages("app.common.exceptions.handlers")
    assert response.status_code == 503
    assert body.code == 503
    assert body.details.status_code == 503
    assert body.message == "A required service is temporarily unavailable"
    assert len(readiness_warnings) == 1
    assert f"dependency={failed_dependency} cause={cause}" in readiness_warnings[0]
    assert any("code=DEPENDENCY_UNAVAILABLE status_code=503" in log for log in boundary_logs)
    assert all(
        record.levelno == (logging.WARNING if record.name == "app.core.health" else logging.ERROR)
        for record in application_logs.records
    )
    for sensitive_text in (SENSITIVE_CONNECTION_TEXT, SENSITIVE_S3_TEXT):
        assert sensitive_text not in response.text
        for record in application_logs.records:
            assert sensitive_text not in logging.Formatter().format(record)


def test_readiness_fails_closed_when_a_dependency_times_out(
    application_logs: LogCollector,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(health, "READINESS_CHECK_TIMEOUT_SECONDS", 0.05)
    application = _application(FakeEngine(), FakeRedis(delay_seconds=30))

    response = TestClient(application).get("/health/ready")

    readiness_warnings = application_logs.messages("app.core.health")
    assert response.status_code == 503
    assert len(readiness_warnings) == 1
    assert "dependency=redis cause=TimeoutError" in readiness_warnings[0]


def test_readiness_names_every_failed_dependency_in_the_logs(
    application_logs: LogCollector,
) -> None:
    application = _application(
        FakeEngine(error=ConnectionRefusedError()),
        FakeRedis(error=ConnectionError()),
    )

    response = TestClient(application).get("/health/ready")

    readiness_warnings = application_logs.messages("app.core.health")
    assert response.status_code == 503
    assert len(readiness_warnings) == 2
    assert any("dependency=postgres" in warning for warning in readiness_warnings)
    assert any("dependency=redis" in warning for warning in readiness_warnings)


def test_readiness_fails_closed_when_postgres_times_out(
    application_logs: LogCollector,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(health, "READINESS_CHECK_TIMEOUT_SECONDS", 0.05)
    application = _application(FakeEngine(delay_seconds=30), FakeRedis())

    response = TestClient(application).get("/health/ready")

    readiness_warnings = application_logs.messages("app.core.health")
    assert response.status_code == 503
    assert len(readiness_warnings) == 1
    assert "dependency=postgres cause=TimeoutError" in readiness_warnings[0]


def test_readiness_fails_closed_when_s3_times_out(
    application_logs: LogCollector,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(health, "READINESS_CHECK_TIMEOUT_SECONDS", 0.05)
    application = _application(FakeEngine(), FakeRedis(), FakeStorage(delay_seconds=30))

    response = TestClient(application).get("/health/ready")

    readiness_warnings = application_logs.messages("app.core.health")
    assert response.status_code == 503
    assert len(readiness_warnings) == 1
    assert "dependency=s3 cause=TimeoutError" in readiness_warnings[0]


def test_readiness_logs_the_vendor_cause_of_a_port_failure(
    application_logs: LogCollector,
) -> None:
    from app.common.exceptions.base import DependencyUnavailableError

    class FailingPortStorage(FakeStorage):
        async def check_bucket(self) -> None:
            try:
                raise PermissionError(SENSITIVE_S3_TEXT)
            except PermissionError as exc:
                raise DependencyUnavailableError("s3") from exc

    application = _application(FakeEngine(), FakeRedis(), FailingPortStorage())

    response = TestClient(application).get("/health/ready")

    readiness_warnings = application_logs.messages("app.core.health")
    assert response.status_code == 503
    assert len(readiness_warnings) == 1
    assert "dependency=s3 cause=PermissionError" in readiness_warnings[0]
    assert SENSITIVE_S3_TEXT not in readiness_warnings[0]
