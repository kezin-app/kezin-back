from pathlib import Path
from urllib.parse import urlparse

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEVELOPMENT_ENV_FILES = (
    PROJECT_ROOT / "config" / "run" / "config.development.env",
    PROJECT_ROOT / "config" / "run" / "config.example.env",
)


def redis_database_index(redis_url: str) -> int:
    return int(urlparse(redis_url).path.lstrip("/") or "0")


def development_setting(
    name: str, env_files: tuple[Path, ...] = DEVELOPMENT_ENV_FILES
) -> str | None:
    for env_file in env_files:
        if not env_file.is_file():
            continue
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() == name:
                return value.split("#", 1)[0].strip().strip("\"'")
    return None


def development_redis_database(env_files: tuple[Path, ...] = DEVELOPMENT_ENV_FILES) -> int | None:
    value = development_setting("REDIS_DB", env_files)
    return None if value is None else int(value)


def development_s3_bucket(env_files: tuple[Path, ...] = DEVELOPMENT_ENV_FILES) -> str | None:
    return development_setting("S3_BUCKET", env_files) or None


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


def s3_bucket_refusal(test_bucket: str, development_bucket: str | None) -> str | None:
    if test_bucket.strip() == (development_bucket or "").strip():
        return (
            f"Storage integration tests write and delete objects and refuse the bucket "
            f"{test_bucket!r}: it is the development S3_BUCKET. Set TEST_S3_BUCKET to another "
            "bucket, such as kezin-media-test."
        )
    return None
