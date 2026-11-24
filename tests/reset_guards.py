from pathlib import Path
from urllib.parse import urlparse

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEVELOPMENT_ENV_FILES = (
    PROJECT_ROOT / "config" / "run" / "config.development.env",
    PROJECT_ROOT / "config" / "run" / "config.example.env",
)


def redis_database_index(redis_url: str) -> int:
    return int(urlparse(redis_url).path.lstrip("/") or "0")


def development_redis_database(env_files: tuple[Path, ...] = DEVELOPMENT_ENV_FILES) -> int | None:
    for env_file in env_files:
        if not env_file.is_file():
            continue
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() == "REDIS_DB":
                return int(value.split("#", 1)[0].strip().strip("\"'"))
    return None


def redis_reset_refusal(test_database: int, development_database: int | None) -> str | None:
    if test_database == 0:
        return (
            "Integration tests flush Redis and refuse database 0. Set TEST_REDIS_DB to 1 or more."
        )
    if test_database == development_database:
        return (
            f"Integration tests flush Redis and refuse database {test_database}: it is the "
            "development REDIS_DB. Set TEST_REDIS_DB to another database."
        )
    return None
