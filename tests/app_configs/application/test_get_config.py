import asyncio
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.common.client_limits import CLIENT_LIMITS
from app.modules.app_configs.application.use_cases.get_config import GetConfigUseCase
from app.modules.app_configs.domain.entities import AppVersionRecord, MapConfigRecord
from app.modules.app_configs.domain.rules.version_gate import UpdateState

NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
MAP = MapConfigRecord(
    "https://t/{z}/{x}/{y}", "© OSM", "https://o", 0, 19, Decimal("1"), Decimal("2")
)


class RepositoryFake:
    def __init__(self, versions: dict[str, AppVersionRecord]) -> None:
        self._versions = versions
        self.version_reads = 0

    async def get_version(self, platform: str) -> AppVersionRecord | None:
        self.version_reads += 1
        return self._versions.get(platform)

    async def get_map_config(self) -> MapConfigRecord:
        return MAP


VERSIONS = {"ios": AppVersionRecord("ios", "1.4.0", "1.2.0", "https://store")}


def _execute(platform: str | None, version: str | None) -> tuple[object, RepositoryFake]:
    repository = RepositoryFake(VERSIONS)
    clock_reads: list[int] = []

    def clock() -> datetime:
        clock_reads.append(1)
        return NOW

    result = asyncio.run(GetConfigUseCase(repository, clock=clock).execute(platform, version))
    assert len(clock_reads) == 1
    return result, repository


def test_without_a_platform_there_is_no_version_gate() -> None:
    result, repository = _execute(None, "1.0.0")

    assert result.version_gate is None  # type: ignore[attr-defined]
    assert repository.version_reads == 0
    assert result.limits is CLIENT_LIMITS  # type: ignore[attr-defined]
    assert result.fetched_at == NOW  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("version", "expected"),
    [(None, UpdateState.NONE), ("1.1.0", UpdateState.MANDATORY), ("1.3.0", UpdateState.OPTIONAL)],
)
def test_the_update_state_follows_the_installed_version(
    version: str | None, expected: UpdateState
) -> None:
    result, _ = _execute("ios", version)

    assert result.version_gate.update is expected  # type: ignore[attr-defined]
    assert result.version_gate.version.store_url == "https://store"  # type: ignore[attr-defined]


def test_an_unconfigured_platform_has_no_version_gate() -> None:
    result, _ = _execute("android", "1.0.0")

    assert result.version_gate is None  # type: ignore[attr-defined]
