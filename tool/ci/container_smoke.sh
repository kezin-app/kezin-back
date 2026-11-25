#!/usr/bin/env bash

set -euo pipefail

readonly image="${1:-kezin-back:local}"
readonly project_name="${CONTAINER_SMOKE_PROJECT:-kezin-back-container-smoke}"
readonly app_port="${CONTAINER_SMOKE_APP_PORT:-58000}"
# The deploy Compose file has no S3 store, so `/health/ready` (PostgreSQL, Redis and S3) cannot
# pass here. The smoke checks that the image starts with valid settings (`/health`), reaches
# PostgreSQL and Redis with the app's own settings, and ships one Alembic head.
readonly health_path="${CONTAINER_SMOKE_HEALTH_PATH:-/health}"
read -r -d '' connectivity_check <<'PYTHON' || true
import asyncio

from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import create_engine


async def main() -> None:
    settings = get_settings()
    engine = create_engine(settings.database_url_async, connect_timeout=5)
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    finally:
        await engine.dispose()
    redis = Redis.from_url(settings.redis_url, socket_connect_timeout=5)
    try:
        await redis.ping()
    finally:
        await redis.aclose()


asyncio.run(main())
PYTHON

cleanup() {
  docker compose \
    --project-name "${project_name}" \
    down \
    --volumes \
    --remove-orphans \
    >/dev/null 2>&1 || true
}

trap cleanup EXIT

export ENVIRONMENT=test
export APP_ENV_FILE=config/run/config.example.env
export CONTAINER_IMAGE="${image}"
export POSTGRES_SCHEME=postgresql
export POSTGRES_USER=postgres
export POSTGRES_PASSWORD=postgres
export POSTGRES_DB=mobile_app_test
export POSTGRES_DOCKER_HOST=postgres
export POSTGRES_PORT=5432
export POSTGRES_HOST_PORT="${CONTAINER_SMOKE_POSTGRES_PORT:-55432}"
export REDIS_SCHEME=redis
export REDIS_DOCKER_HOST=redis
export REDIS_PORT=6379
export REDIS_DB=0
export REDIS_HOST_PORT="${CONTAINER_SMOKE_REDIS_PORT:-56379}"
export APP_PORT="${app_port}"

docker compose \
  --project-name "${project_name}" \
  up \
  --detach \
  postgres \
  redis \
  app

for _ in $(seq 1 60); do
  if curl \
    --fail \
    --silent \
    --show-error \
    "http://127.0.0.1:${app_port}${health_path}" &&
    docker compose --project-name "${project_name}" exec -T app \
      python -c "${connectivity_check}" >/dev/null 2>&1; then
    heads="$(docker compose --project-name "${project_name}" exec -T app python -m alembic heads)"
    if [[ "$(grep -c '(head)' <<<"${heads}")" -eq 1 ]]; then
      exit 0
    fi
    echo "Expected one Alembic head in the image, got: ${heads:-none}" >&2
    exit 1
  fi
  sleep 2
done

echo "The app did not answer ${health_path} and reach PostgreSQL and Redis in time." >&2
docker compose \
  --project-name "${project_name}" \
  exec -T app python -c "${connectivity_check}" || true
docker compose \
  --project-name "${project_name}" \
  logs \
  --tail=100 \
  app

exit 1
