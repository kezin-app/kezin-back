import pytest

from tests.xdist_worker import WorkerResourcesError, apply_xdist_worker_resources


def _environment(**values: str) -> dict[str, str]:
    return {
        "TEST_POSTGRES_DB": "kezin_test_synthetic",
        "TEST_REDIS_DB": "7",
        "TEST_S3_BUCKET": "kezin-media-test-synthetic",
        "TEST_REDIS_DBS": "11,12,13,14",
        "RUN_INTEGRATION_TESTS": "1",
        **values,
    }


def test_outside_xdist_the_worktree_stores_stay() -> None:
    environment = _environment()

    apply_xdist_worker_resources(environment)

    assert environment == _environment()


def test_a_worker_gets_its_own_database_redis_database_and_bucket() -> None:
    environment = _environment(PYTEST_XDIST_WORKER="gw2")

    apply_xdist_worker_resources(environment)

    assert environment["TEST_POSTGRES_DB"] == "kezin_test_synthetic_gw2"
    assert environment["TEST_REDIS_DB"] == "13"
    assert environment["TEST_S3_BUCKET"] == "kezin-media-test-synthetic-gw2"


def test_two_workers_never_share_a_store() -> None:
    first = _environment(PYTEST_XDIST_WORKER="gw0")
    second = _environment(PYTEST_XDIST_WORKER="gw1")

    apply_xdist_worker_resources(first)
    apply_xdist_worker_resources(second)

    for name in ("TEST_POSTGRES_DB", "TEST_REDIS_DB", "TEST_S3_BUCKET"):
        assert first[name] != second[name]


def test_an_integration_worker_without_a_redis_database_is_refused() -> None:
    environment = _environment(PYTEST_XDIST_WORKER="gw4")

    with pytest.raises(WorkerResourcesError, match="TEST_REDIS_DBS"):
        apply_xdist_worker_resources(environment)


def test_a_unit_only_worker_needs_no_redis_database() -> None:
    environment = _environment(
        PYTEST_XDIST_WORKER="gw0", TEST_REDIS_DBS="", RUN_INTEGRATION_TESTS=""
    )

    apply_xdist_worker_resources(environment)

    assert environment["TEST_POSTGRES_DB"] == "kezin_test_synthetic"
