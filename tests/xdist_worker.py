"""Give each pytest-xdist worker its own test database, Redis database and S3 bucket.

`make test-all` runs the suite on several xdist workers. Every worker resets the stores before
each test, so two workers must never share one. The Makefile passes the worktree's names
(TEST_POSTGRES_DB, TEST_S3_BUCKET) and one Redis database per worker in TEST_REDIS_DBS;
worker `gw<n>` uses `<database>_gw<n>`, `<bucket>-gw<n>` and the n-th Redis database.
`make test-up` creates those resources, each worker migrates its database when its session
starts, and `make test-drop` removes the databases and frees the Redis databases.
Outside xdist (a plain `pytest` or `-n 0`) nothing changes.
"""

import os
from collections.abc import MutableMapping


class WorkerResourcesError(RuntimeError):
    pass


def worker_id(environment: MutableMapping[str, str]) -> str | None:
    worker = environment.get("PYTEST_XDIST_WORKER", "").strip()
    return worker or None


def worker_index(worker: str) -> int:
    if not worker.startswith("gw") or not worker[2:].isdigit():
        raise WorkerResourcesError(f"Unexpected pytest-xdist worker id {worker!r}")
    return int(worker[2:])


def worker_database(database: str, worker: str) -> str:
    return f"{database}_{worker}"


def worker_bucket(bucket: str, worker: str) -> str:
    return f"{bucket}-{worker}"


def apply_xdist_worker_resources(environment: MutableMapping[str, str] | None = None) -> None:
    """Point the TEST_* variables of an xdist worker at that worker's own stores."""
    environment = os.environ if environment is None else environment
    worker = worker_id(environment)
    if worker is None:
        return
    index = worker_index(worker)
    redis_databases = [
        value.strip() for value in environment.get("TEST_REDIS_DBS", "").split(",") if value
    ]
    if index >= len(redis_databases):
        if environment.get("RUN_INTEGRATION_TESTS") != "1":
            # Unit tests never touch the stores; any worker count is fine for them.
            return
        raise WorkerResourcesError(
            f"pytest-xdist worker {worker} has no Redis database: TEST_REDIS_DBS lists "
            f"{len(redis_databases)}. Run the suite through make (make test-all), or pass one "
            "Redis database per worker in TEST_REDIS_DBS."
        )
    environment["TEST_POSTGRES_DB"] = worker_database(
        environment.get("TEST_POSTGRES_DB") or "kezin_test", worker
    )
    environment["TEST_REDIS_DB"] = redis_databases[index]
    environment["TEST_S3_BUCKET"] = worker_bucket(
        environment.get("TEST_S3_BUCKET") or "kezin-media-test", worker
    )
