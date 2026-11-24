from pathlib import Path

from tests.reset_guards import (
    development_redis_database,
    redis_database_index,
    redis_reset_refusal,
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
