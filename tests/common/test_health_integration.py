import asyncio

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from app.common.responses.error_response import ErrorResponse
from app.core.database import create_engine

pytestmark = pytest.mark.integration

UNREACHABLE_POSTGRES_URL = "postgresql+asyncpg://synthetic:synthetic@127.0.0.1:1/synthetic"
UNREACHABLE_REDIS_URL = "redis://127.0.0.1:1/0"


def test_readiness_reports_ready_with_real_postgres_and_redis(
    integration_client: TestClient,
) -> None:
    response = integration_client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"postgres": "ok", "redis": "ok"}}


def test_readiness_returns_503_when_postgres_is_unreachable(
    integration_client: TestClient,
) -> None:
    application = integration_client.app
    reachable_engine = application.state.engine
    unreachable_engine = create_engine(UNREACHABLE_POSTGRES_URL, connect_timeout=1)
    application.state.engine = unreachable_engine
    try:
        response = integration_client.get("/health/ready")
    finally:
        application.state.engine = reachable_engine
        asyncio.run(unreachable_engine.dispose())

    assert response.status_code == 503
    assert ErrorResponse.model_validate(response.json()).code == 503


def test_readiness_returns_503_when_redis_is_unreachable(
    integration_client: TestClient,
) -> None:
    application = integration_client.app
    reachable_redis = application.state.redis
    unreachable_redis = Redis.from_url(UNREACHABLE_REDIS_URL, decode_responses=False)
    application.state.redis = unreachable_redis
    try:
        response = integration_client.get("/health/ready")
    finally:
        application.state.redis = reachable_redis
        asyncio.run(unreachable_redis.aclose())

    assert response.status_code == 503
    assert ErrorResponse.model_validate(response.json()).code == 503
