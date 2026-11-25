import asyncio
import logging

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from app.common.responses.error_response import ErrorResponse
from app.core.database import create_engine

pytestmark = pytest.mark.integration

UNREACHABLE_POSTGRES_URL = "postgresql+asyncpg://synthetic:synthetic@127.0.0.1:1/synthetic"
UNREACHABLE_REDIS_URL = "redis://127.0.0.1:1/0"


def _readiness_warnings(client: TestClient) -> tuple[int, list[str]]:
    """Readiness status and the readiness warnings logged for that one request."""
    records: list[logging.LogRecord] = []
    collector = logging.Handler()
    collector.emit = records.append  # type: ignore[method-assign]
    health_logger = logging.getLogger("app.core.health")
    health_logger.addHandler(collector)
    try:
        response = client.get("/health/ready")
    finally:
        health_logger.removeHandler(collector)
    if response.status_code == 503:
        assert ErrorResponse.model_validate(response.json()).code == 503
    return response.status_code, [record.getMessage() for record in records]


def test_readiness_reports_ready_with_real_postgres_and_redis(
    integration_client: TestClient,
) -> None:
    # S3 is the stack's store locally and a passing stub on CI (`stub_storage_without_s3_store`).
    response = integration_client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"postgres": "ok", "redis": "ok", "s3": "ok"},
    }


def test_readiness_returns_503_when_postgres_is_unreachable(
    integration_client: TestClient,
) -> None:
    application = integration_client.app
    reachable_engine = application.state.engine
    unreachable_engine = create_engine(UNREACHABLE_POSTGRES_URL, connect_timeout=1)
    application.state.engine = unreachable_engine
    try:
        status_code, warnings = _readiness_warnings(integration_client)
    finally:
        application.state.engine = reachable_engine
        asyncio.run(unreachable_engine.dispose())

    assert status_code == 503
    assert len(warnings) == 1
    assert "readiness_check_failed dependency=postgres" in warnings[0]


def test_readiness_returns_503_when_redis_is_unreachable(
    integration_client: TestClient,
) -> None:
    application = integration_client.app
    reachable_redis = application.state.redis
    unreachable_redis = Redis.from_url(UNREACHABLE_REDIS_URL, decode_responses=False)
    application.state.redis = unreachable_redis
    try:
        status_code, warnings = _readiness_warnings(integration_client)
    finally:
        application.state.redis = reachable_redis
        asyncio.run(unreachable_redis.aclose())

    assert status_code == 503
    assert len(warnings) == 1
    assert "readiness_check_failed dependency=redis" in warnings[0]
