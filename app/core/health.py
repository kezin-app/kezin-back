import asyncio
import logging
from collections.abc import Awaitable
from typing import Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.common.exceptions.base import DependencyUnavailableError
from app.common.responses.error_response import ErrorResponse
from app.core.config import get_settings
from app.core.database import get_engine
from app.core.redis import get_redis
from app.core.storage import S3_DEPENDENCY, ObjectStorage, get_object_storage

READINESS_CHECK_TIMEOUT_SECONDS = 2.0

logger = logging.getLogger(__name__)

router = APIRouter(tags=["system"])


class ReadinessResponse(BaseModel):
    status: Literal["ready"]
    checks: dict[str, Literal["ok"]]


async def _ping_postgres(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


async def _ping_redis(redis: Redis) -> None:
    await redis.ping()


async def _check_s3_bucket(storage: ObjectStorage) -> None:
    await storage.check_bucket()


async def _is_available(dependency: str, ping: Awaitable[None]) -> bool:
    try:
        async with asyncio.timeout(READINESS_CHECK_TIMEOUT_SECONDS):
            await ping
    except Exception as exc:
        # A port's own failure keeps the vendor error as its cause; log that category.
        cause = exc.__cause__ if isinstance(exc, DependencyUnavailableError) else exc
        logger.warning(
            "readiness_check_failed dependency=%s cause=%s",
            dependency,
            type(cause or exc).__name__,
        )
        return False
    return True


@router.get("/health")
async def health() -> dict[str, str]:
    settings = get_settings()
    return {"status": settings.health_status, "environment": settings.environment}


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "A dependency is unavailable",
        },
    },
)
async def ready(
    engine: AsyncEngine = Depends(get_engine),
    redis: Redis = Depends(get_redis),
    storage: ObjectStorage = Depends(get_object_storage),
) -> ReadinessResponse:
    pings = {
        "postgres": _ping_postgres(engine),
        "redis": _ping_redis(redis),
        S3_DEPENDENCY: _check_s3_bucket(storage),
    }
    availability = await asyncio.gather(
        *(_is_available(dependency, ping) for dependency, ping in pings.items()),
    )
    for dependency, is_available in zip(pings, availability, strict=True):
        if not is_available:
            raise DependencyUnavailableError(dependency)
    return ReadinessResponse(status="ready", checks=dict.fromkeys(pings, "ok"))
