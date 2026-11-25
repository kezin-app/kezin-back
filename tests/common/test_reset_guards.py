from pathlib import Path

from tests.reset_guards import (
    development_redis_database,
    development_s3_bucket,
    redis_database_index,
    redis_reset_refusal,
    s3_bucket_refusal,
)


def test_redis_database_zero_is_refused() -> None:
    refusal = redis_reset_refusal(0, None)

    assert refusal is not None
    assert "database 0" in refusal


def test_development_redis_database_is_refused() -> None:
    refusal = redis_reset_refusal(3, 3)

    assert refusal is not None
    assert "development REDIS_DB" in refusal


def test_dedicated_redis_database_is_allowed() -> None:
    assert redis_reset_refusal(1, 0) is None
    assert redis_reset_refusal(1, None) is None


def test_redis_database_index_is_read_from_the_url() -> None:
    assert redis_database_index("redis://127.0.0.1:6379/4") == 4
    assert redis_database_index("redis://127.0.0.1:6379") == 0


def test_development_redis_database_is_read_from_the_first_existing_env_file(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "missing.env"
    present = tmp_path / "present.env"
    present.write_text("REDIS_HOST=127.0.0.1\nREDIS_DB=5 # synthetic\n", encoding="utf-8")

    assert development_redis_database((missing, present)) == 5
    assert development_redis_database((missing,)) is None


def test_development_s3_bucket_is_refused_as_the_test_bucket() -> None:
    refusal = s3_bucket_refusal("synthetic-media", "synthetic-media")

    assert refusal is not None
    assert "development S3_BUCKET" in refusal


def test_dedicated_s3_test_bucket_is_allowed() -> None:
    assert s3_bucket_refusal("synthetic-media-test", "synthetic-media") is None
    assert s3_bucket_refusal("synthetic-media-test", None) is None


def test_development_s3_bucket_is_read_from_the_first_existing_env_file(tmp_path: Path) -> None:
    missing = tmp_path / "missing.env"
    present = tmp_path / "present.env"
    present.write_text(
        "S3_REGION=us-east-1\nS3_BUCKET=synthetic-media # synthetic\n", encoding="utf-8"
    )

    assert development_s3_bucket((missing, present)) == "synthetic-media"
    assert development_s3_bucket((missing,)) is None
