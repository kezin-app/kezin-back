import json
from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

from app.modules.audits.domain.entities import ActionEntryFields
from app.modules.audits.domain.rules.entry_hash import canonical_json, compute_entry_hash

ENTRY = ActionEntryFields(
    id=UUID("00000000-0000-7000-8000-000000000001"),
    occurred_at=datetime(2026, 11, 30, 10, 0, 0, 123456, tzinfo=UTC),
    actor_kind="staff",
    actor_id=UUID("00000000-0000-4000-8000-0000000000aa"),
    actor_role="moderator",
    session_id=None,
    is_emergency=False,
    action="users.user.suspend",
    module="users",
    object_type="user",
    object_id=UUID("00000000-0000-4000-8000-0000000000bb"),
    case_id=None,
    rule_code="P1",
    reason="Тест",
    evidence_ref=None,
    authority_order_ref=None,
    details={"b": 1, "a": {"y": [1, 2], "x": None}},
    request_id=None,
)


def test_canonical_json_sorts_keys_and_writes_utc_timestamps_with_z() -> None:
    document = canonical_json(ENTRY)

    assert " " not in document.replace("Тест", "")
    assert json.loads(document)["occurred_at"] == "2026-11-30T10:00:00.123456Z"
    assert list(json.loads(document)) == sorted(json.loads(document))
    assert document.index('"a"') < document.index('"b"')
    assert "Тест" in document


def test_the_timestamp_is_written_in_utc_whatever_the_zone_of_the_value() -> None:
    almaty = timezone(timedelta(hours=5))
    shifted = ENTRY.__class__(
        **{**ENTRY.__dict__, "occurred_at": ENTRY.occurred_at.astimezone(almaty)}
    )

    assert canonical_json(shifted) == canonical_json(ENTRY)


def test_the_hash_depends_on_the_previous_hash_and_on_every_field() -> None:
    first = compute_entry_hash(None, ENTRY)
    chained = compute_entry_hash(first, ENTRY)
    changed = compute_entry_hash(None, ENTRY.__class__(**{**ENTRY.__dict__, "reason": "Другое"}))

    assert len(first) == 64
    assert len({first, chained, changed}) == 3


def test_the_first_hash_uses_an_empty_previous_hash() -> None:
    assert compute_entry_hash(None, ENTRY) == compute_entry_hash("", ENTRY)
