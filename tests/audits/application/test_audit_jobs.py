import asyncio
import logging
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audits.application.jobs import (
    PURGE_ACCESS_LOG_CRON,
    PURGE_ACCESS_LOG_JOB_NAME,
    VERIFY_CHAIN_CRON,
    VERIFY_CHAIN_JOB_NAME,
    purge_access_log_job,
    verify_chain_job,
)
from app.modules.audits.application.use_cases.verify_chain import VerifyChainUseCase
from app.modules.audits.domain.entities import AccessEntryFields, StoredActionEntry
from app.modules.audits.domain.rules.entry_hash import compute_entry_hash
from tests.audits.domain.test_chain_check import _fields
from tests.audits.fakes import FakeAccessRepository, FakeChainRepository, FakeStaffAlerts

DB_SESSION = cast(AsyncSession, object())
# 23:30 UTC on the 29th is 04:30 on the 30th in Almaty: the job checks the 29th (Almaty).
TICK = datetime(2026, 11, 29, 23, 30, tzinfo=UTC)


def _access(purge_after: date) -> AccessEntryFields:
    return AccessEntryFields(
        id=uuid4(),
        occurred_at=TICK,
        actor_id=uuid4(),
        actor_role="admin",
        is_emergency=False,
        access_kind="profile_view",
        object_type="user",
        object_id=None,
        reason=None,
        case_id=None,
        details={},
        purge_after=purge_after,
    )


def _entries(at: list[datetime]) -> list[StoredActionEntry]:
    entries: list[StoredActionEntry] = []
    prev: str | None = None
    for seq, moment in enumerate(at, start=1):
        fields = replace(_fields(seq), occurred_at=moment)
        entry_hash = compute_entry_hash(prev, fields)
        entries.append(StoredActionEntry(fields, seq, prev, entry_hash))
        prev = entry_hash
    return entries


# 28th 19:00 UTC to 29th 19:00 UTC is the 29th in Almaty.
INSIDE = [datetime(2026, 11, 29, h, 0, tzinfo=UTC) for h in (1, 8, 15)]
BEFORE = datetime(2026, 11, 28, 18, 59, tzinfo=UTC)
AFTER = datetime(2026, 11, 29, 19, 0, tzinfo=UTC)


def test_jobs_run_daily_at_four_and_half_past_four_in_almaty() -> None:
    purge = purge_access_log_job(lambda session: FakeAccessRepository())
    verify = verify_chain_job(lambda session: FakeChainRepository([]), FakeStaffAlerts())

    assert (purge.name, purge.cron) == (PURGE_ACCESS_LOG_JOB_NAME, PURGE_ACCESS_LOG_CRON)
    assert (verify.name, verify.cron) == (VERIFY_CHAIN_JOB_NAME, VERIFY_CHAIN_CRON)
    assert (purge.name, purge.cron) == ("audits.purge_access_log", "0 23 * * *")
    assert (verify.name, verify.cron) == ("audits.verify_chain", "30 23 * * *")


def test_purge_deletes_entries_whose_day_has_passed_by_the_almaty_date(
    caplog: pytest.LogCaptureFixture,
) -> None:
    repository = FakeAccessRepository()
    # The tick is the 30th in Almaty although it is the 29th in UTC.
    old, due_today = _access(date(2026, 11, 29)), _access(date(2026, 11, 30))
    repository.entries = [old, due_today]
    job = purge_access_log_job(lambda session: repository, clock=lambda: TICK + timedelta(days=9))

    with caplog.at_level(logging.INFO, logger="app.modules.audits.application.jobs"):
        asyncio.run(job.handler(DB_SESSION, {"timestamp": int(TICK.timestamp())}))

    assert repository.purged_before == [date(2026, 11, 30)]
    assert repository.entries == [due_today]
    assert [record.getMessage() for record in caplog.records] == [
        "audit_access_log_purged deleted=1"
    ]


def _verify(
    entries: list[StoredActionEntry], alerts: FakeStaffAlerts, **options: Any
) -> UUID | None:
    reader = FakeChainRepository(entries)
    return asyncio.run(
        VerifyChainUseCase(reader, alerts, clock=lambda: TICK, **options).execute(DB_SESSION)
    )


def test_an_intact_day_sends_no_alert(caplog: pytest.LogCaptureFixture) -> None:
    alerts = FakeStaffAlerts()

    with caplog.at_level(logging.INFO):
        assert _verify(_entries([BEFORE, *INSIDE, AFTER]), alerts) is None

    assert alerts.sent == []
    assert "audit_chain_verified day=2026-11-29" in caplog.text


def test_a_tampered_entry_sends_one_alert_and_logs_the_id_not_the_row(
    caplog: pytest.LogCaptureFixture,
) -> None:
    entries = _entries([BEFORE, *INSIDE, AFTER])
    entries[2] = replace(
        entries[2], fields=replace(entries[2].fields, details={"n": 1, "secret": "x"})
    )
    alerts = FakeStaffAlerts()

    with caplog.at_level(logging.ERROR):
        broken = _verify(entries, alerts)

    assert broken == entries[2].fields.id
    assert alerts.sent == [
        {
            "alert_type": "audit_chain_mismatch",
            "roles": ("super_admin",),
            "object_type": "audit_entry",
            "object_id": entries[2].fields.id,
            "params": {},
        }
    ]
    assert str(entries[2].fields.id) in caplog.text
    assert "secret" not in caplog.text


def test_the_first_entry_of_the_day_must_link_to_the_entry_before() -> None:
    entries = _entries([BEFORE, *INSIDE])
    entries[1] = replace(entries[1], prev_hash="f" * 64)
    alerts = FakeStaffAlerts()

    assert _verify(entries, alerts) == entries[1].fields.id
    assert len(alerts.sent) == 1


def test_a_day_without_entries_and_a_log_opened_that_day_are_intact() -> None:
    alerts = FakeStaffAlerts()

    assert _verify([], alerts) is None
    assert _verify(_entries(INSIDE), alerts) is None
    assert alerts.sent == []


def test_the_window_is_the_previous_almaty_day_and_batches_are_followed() -> None:
    reader = FakeChainRepository(_entries([BEFORE, *INSIDE, AFTER]))
    alerts = FakeStaffAlerts()

    result = asyncio.run(
        VerifyChainUseCase(reader, alerts, clock=lambda: TICK, batch_size=1).execute(DB_SESSION)
    )

    assert result is None
    start, end = reader.windows[0]
    assert (start.astimezone(UTC), end.astimezone(UTC)) == (
        datetime(2026, 11, 28, 19, 0, tzinfo=UTC),
        datetime(2026, 11, 29, 19, 0, tzinfo=UTC),
    )
    assert len(reader.windows) == 4


def test_a_failing_alert_propagates_so_the_run_is_retried() -> None:
    class Failing(FakeStaffAlerts):
        async def send(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError("alert store down")

    entries = _entries(INSIDE)
    entries[0] = replace(entries[0], entry_hash="0" * 64)

    with pytest.raises(RuntimeError):
        _verify(entries, Failing())
