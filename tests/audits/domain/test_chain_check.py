from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

from app.modules.audits.domain.entities import ActionEntryFields, StoredActionEntry
from app.modules.audits.domain.rules.chain_check import first_broken_entry
from app.modules.audits.domain.rules.entry_hash import compute_entry_hash
from app.modules.audits.domain.rules.retention import almaty_day_bounds


def _fields(n: int) -> ActionEntryFields:
    return ActionEntryFields(
        id=uuid4(),
        occurred_at=datetime(2026, 11, 29, 10, n, tzinfo=UTC),
        actor_kind="system",
        actor_id=None,
        actor_role=None,
        session_id=None,
        is_emergency=False,
        action="auth.staff.locked",
        module="auth",
        object_type="staff_account",
        object_id=uuid4(),
        case_id=None,
        rule_code=None,
        reason=None,
        evidence_ref=None,
        authority_order_ref=None,
        details={"n": n},
        request_id=None,
    )


def _chain(length: int, start_hash: str | None = None) -> list[StoredActionEntry]:
    entries: list[StoredActionEntry] = []
    prev = start_hash
    for n in range(length):
        fields = _fields(n)
        entry_hash = compute_entry_hash(prev, fields)
        entries.append(StoredActionEntry(fields, n + 1, prev, entry_hash))
        prev = entry_hash
    return entries


def test_an_intact_segment_has_no_broken_entry() -> None:
    assert first_broken_entry(None, _chain(4)) is None
    assert first_broken_entry("a" * 64, _chain(3, "a" * 64)) is None
    assert first_broken_entry(None, []) is None


def test_an_altered_row_is_the_first_broken_entry() -> None:
    chain = _chain(4)
    chain[2] = replace(chain[2], fields=replace(chain[2].fields, details={"n": 99}))

    assert first_broken_entry(None, chain) == chain[2].fields.id


def test_a_broken_link_is_found_even_when_every_row_hash_is_valid() -> None:
    chain = _chain(4)
    del chain[1]

    assert first_broken_entry(None, chain) == chain[1].fields.id


def test_the_first_entry_must_link_to_the_entry_before_the_segment() -> None:
    chain = _chain(2, "a" * 64)

    assert first_broken_entry("b" * 64, chain) == chain[0].fields.id
    assert first_broken_entry(None, chain) == chain[0].fields.id


def test_a_day_is_the_half_open_interval_in_almaty() -> None:
    from datetime import date

    start, end = almaty_day_bounds(date(2026, 11, 29))

    assert start.astimezone(UTC) == datetime(2026, 11, 28, 19, 0, tzinfo=UTC)
    assert end.astimezone(UTC) == datetime(2026, 11, 29, 19, 0, tzinfo=UTC)
