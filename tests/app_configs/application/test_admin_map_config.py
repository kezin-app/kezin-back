import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.staff_credentials import StaffAccountState
from app.modules.app_configs.application.dto import UpdateMapConfigCommand
from app.modules.app_configs.application.use_cases.get_map_config import GetMapConfigUseCase
from app.modules.app_configs.application.use_cases.update_map_config import (
    UpdateMapConfigUseCase,
)
from app.modules.app_configs.domain.entities import AdminMapConfigRecord
from app.modules.app_configs.domain.exceptions import AttributionRequiredError, TileUrlInvalidError

STAFF = StaffPrincipal(uuid4(), uuid4(), StaffRole.ADMIN, 1)
EARLIER = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
OSM = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
MAPTILER = "https://api.maptiler.com/maps/streets/{z}/{x}/{y}.png?key=pk123"
SEEDED = AdminMapConfigRecord(
    tile_url_template=OSM,
    attribution_text="© OpenStreetMap contributors",
    attribution_url="https://www.openstreetmap.org/copyright",
    min_zoom=1,
    max_zoom=19,
    default_center_lat=Decimal("43.238949"),
    default_center_lng=Decimal("76.889709"),
    updated_at=EARLIER,
)


class _Log:
    def __init__(self) -> None:
        self.steps: list[str] = []


class _MapConfig:
    def __init__(self, log: _Log, *, missing: bool = False) -> None:
        self.log = log
        self.missing = missing
        self.written: dict[str, Any] | None = None

    async def get(self) -> AdminMapConfigRecord:
        self.log.steps.append("get")
        return SEEDED

    async def lock(self) -> AdminMapConfigRecord:
        self.log.steps.append("lock")
        if self.missing:
            raise LookupError("app_map_config has no row")
        return SEEDED

    async def update(self, **values: Any) -> AdminMapConfigRecord:
        self.log.steps.append("write")
        self.written = dict(values)
        stored = {key: value for key, value in values.items() if key not in ("staff_id", "now")}
        return AdminMapConfigRecord(**stored, updated_at=values["now"])


class _AuditService:
    def __init__(self, log: _Log, *, fail: bool = False) -> None:
        self.log = log
        self.fail = fail
        self.entries: list[Any] = []

    async def record_action(self, session: Any, entry: Any) -> UUID:
        self.log.steps.append("audit")
        if self.fail:
            raise RuntimeError("audit insert failed")
        self.entries.append(entry)
        return uuid4()


class _Credentials:
    async def get_staff_accounts(self, ids: Sequence[UUID]) -> Mapping[UUID, StaffAccountState]:
        return {STAFF.user_id: StaffAccountState("s@example.test", "active", False, None)}


class _UnitOfWork:
    def __init__(self, log: _Log) -> None:
        self.log = log

    async def commit(self) -> None:
        self.log.steps.append("commit")

    async def rollback(self) -> None:
        self.log.steps.append("rollback")


def _use_case(
    *, audit_fails: bool = False, missing: bool = False
) -> tuple[UpdateMapConfigUseCase, _Log, _MapConfig, _AuditService, list[int]]:
    log = _Log()
    map_config = _MapConfig(log, missing=missing)
    service = _AuditService(log, fail=audit_fails)
    audit = AdminAuditContext(
        service=service,  # type: ignore[arg-type]
        session_maker=None,  # type: ignore[arg-type]
        credentials=_Credentials(),  # type: ignore[arg-type]
    )
    clock_reads: list[int] = []

    def clock() -> datetime:
        clock_reads.append(1)
        return NOW

    use_case = UpdateMapConfigUseCase(
        map_config,
        audit,
        None,  # type: ignore[arg-type]
        _UnitOfWork(log),
        clock=clock,
    )
    return use_case, log, map_config, service, clock_reads


def _command(**overrides: Any) -> UpdateMapConfigCommand:
    values: dict[str, Any] = {
        "tile_url_template": MAPTILER,
        "attribution_text": "© MapTiler © OpenStreetMap contributors",
        "attribution_url": "https://www.maptiler.com/copyright/",
        "min_zoom": 3,
        "max_zoom": 18,
        "default_center_lat": Decimal("43.2389"),
        "default_center_lng": Decimal("76.8897"),
        **overrides,
    }
    return UpdateMapConfigCommand(**values)


def test_an_update_locks_writes_audits_last_and_commits_with_one_clock_read() -> None:
    use_case, log, map_config, service, clock_reads = _use_case()

    result = asyncio.run(use_case.execute(STAFF, _command()))

    assert log.steps == ["lock", "write", "audit", "commit"]
    assert len(clock_reads) == 1
    assert map_config.written is not None
    assert (map_config.written["staff_id"], map_config.written["now"]) == (STAFF.user_id, NOW)
    assert result.tile_url_template == MAPTILER
    assert result.updated_at == NOW
    [entry] = service.entries
    assert entry.action == "app_configs.map_config.updated"
    assert entry.module == "app_configs"
    assert entry.object_type == "map_config"
    assert entry.object_id is None
    assert entry.reason is None
    assert entry.actor.actor_id == STAFF.user_id
    assert entry.details == {
        "before": {
            "tile_url_template": OSM,
            "attribution_text": "© OpenStreetMap contributors",
            "attribution_url": "https://www.openstreetmap.org/copyright",
            "min_zoom": 1,
            "max_zoom": 19,
            "default_center": {"lat": "43.238949", "lng": "76.889709"},
        },
        "after": {
            "tile_url_template": MAPTILER,
            "attribution_text": "© MapTiler © OpenStreetMap contributors",
            "attribution_url": "https://www.maptiler.com/copyright/",
            "min_zoom": 3,
            "max_zoom": 18,
            "default_center": {"lat": "43.2389", "lng": "76.8897"},
        },
    }


def test_an_unchanged_body_is_still_written_and_audited() -> None:
    use_case, log, *_ = _use_case()
    unchanged = _command(
        tile_url_template=SEEDED.tile_url_template,
        attribution_text=SEEDED.attribution_text,
        attribution_url=SEEDED.attribution_url,
        min_zoom=SEEDED.min_zoom,
        max_zoom=SEEDED.max_zoom,
        default_center_lat=SEEDED.default_center_lat,
        default_center_lng=SEEDED.default_center_lng,
    )

    asyncio.run(use_case.execute(STAFF, unchanged))

    assert log.steps == ["lock", "write", "audit", "commit"]


@pytest.mark.parametrize(
    ("command", "error"),
    [
        (_command(tile_url_template="https://t.example.org/{z}/{x}.png"), TileUrlInvalidError),
        (
            _command(tile_url_template="http://tile.example.org/{z}/{x}/{y}.png"),
            TileUrlInvalidError,
        ),
        (
            _command(tile_url_template="https://t.example.org/{z}/{x}/{y}.png?u={user_id}"),
            TileUrlInvalidError,
        ),
        (_command(attribution_text="© MapTiler"), AttributionRequiredError),
    ],
)
def test_a_refused_body_writes_nothing_and_rolls_back(
    command: UpdateMapConfigCommand, error: type[Exception]
) -> None:
    use_case, log, map_config, service, _ = _use_case()

    with pytest.raises(error):
        asyncio.run(use_case.execute(STAFF, command))

    assert log.steps == ["rollback"]
    assert map_config.written is None
    assert service.entries == []


def test_a_failing_audit_insert_rolls_the_write_back() -> None:
    use_case, log, *_ = _use_case(audit_fails=True)

    with pytest.raises(RuntimeError):
        asyncio.run(use_case.execute(STAFF, _command()))

    assert log.steps == ["lock", "write", "audit", "rollback"]


def test_a_missing_map_row_is_a_defect_and_rolls_back() -> None:
    use_case, log, *_ = _use_case(missing=True)

    with pytest.raises(LookupError):
        asyncio.run(use_case.execute(STAFF, _command()))

    assert log.steps == ["lock", "rollback"]


def test_the_get_returns_the_stored_row_without_writing() -> None:
    log = _Log()

    result = asyncio.run(GetMapConfigUseCase(_MapConfig(log)).execute())

    assert result == SEEDED
    assert log.steps == ["get"]


def test_a_failing_rollback_is_logged_and_the_original_error_is_raised(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def failing_rollback(self: _UnitOfWork) -> None:
        self.log.steps.append("rollback")
        raise ConnectionError("synthetic rollback failure")

    monkeypatch.setattr(_UnitOfWork, "rollback", failing_rollback)
    use_case, log, *_ = _use_case(audit_fails=True)

    with pytest.raises(RuntimeError, match="audit insert failed"):
        asyncio.run(use_case.execute(STAFF, _command()))

    assert log.steps[-1] == "rollback"
    assert "app_configs_map_config_rollback_failed" in caplog.text
