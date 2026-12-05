"""Staff-only response of `admin_participations_list_participations` (story 15-12): every stored
end reason is shown as is, `blocked` included (DECISIONS D-A5), Waitlist rows carry nulls, and the
staff-only flags never reach a non-admin `/v1` schema (BRQ-02 R1, R4; BRQ-05 R9)."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.common.contracts.event_facts import EventRefValue
from app.main import create_app
from app.modules.participations.api.schemas import AdminParticipationItem
from app.modules.participations.application.dto import AdminParticipationItemDto
from app.modules.participations.domain.entities import AdminParticipationRow
from app.modules.participations.domain.enums import AdminParticipationKind, EndReason, JoinPath

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
STAFF_ONLY = {"late_withdrawal", "via_reliability_restriction"}


def _event() -> EventRefValue:
    return EventRefValue(
        event_id=uuid4(),
        title="Evening board games",
        type="public",
        state="completed",
        start_at=NOW,
        end_at=NOW,
    )


def _row(**overrides: Any) -> AdminParticipationRow:
    values: dict[str, Any] = {
        "id": uuid4(),
        "kind": AdminParticipationKind.PARTICIPATION,
        "event_id": uuid4(),
        "status": "left",
        "join_path": JoinPath.APPROVAL,
        "confirmed": False,
        "late_withdrawal": False,
        "via_reliability_restriction": True,
        "end_reason": EndReason.BLOCKED,
        "created_at": NOW,
        "joined_at": NOW,
        "left_at": NOW,
    }
    values.update(overrides)
    return AdminParticipationRow(**values)


def test_a_participation_ended_by_a_block_shows_the_blocked_reason() -> None:
    item = AdminParticipationItem.from_dto(AdminParticipationItemDto(_row(), _event()))

    body = item.model_dump(mode="json")
    assert body["end_reason"] == "blocked"
    assert body["join_path"] == "approval"
    assert body["via_reliability_restriction"] is True


@pytest.mark.parametrize("reason", list(EndReason))
def test_every_stored_end_reason_is_shown_as_is(reason: EndReason) -> None:
    item = AdminParticipationItem.from_dto(
        AdminParticipationItemDto(_row(end_reason=reason), _event())
    )

    assert item.model_dump(mode="json")["end_reason"] == reason.value


def test_a_waitlist_entry_carries_no_join_path_confirmation_or_end_reason() -> None:
    row = _row(
        kind=AdminParticipationKind.WAITLIST_ENTRY,
        status="waiting",
        join_path=None,
        confirmed=None,
        via_reliability_restriction=False,
        end_reason=None,
        joined_at=None,
        left_at=None,
    )

    body = AdminParticipationItem.from_dto(AdminParticipationItemDto(row, _event())).model_dump(
        mode="json"
    )

    assert body["kind"] == "waitlist_entry"
    assert body["status"] == "waiting"
    assert (body["join_path"], body["confirmed"], body["end_reason"]) == (None, None, None)


def test_the_staff_only_flags_appear_only_in_admin_operations() -> None:
    document = create_app().openapi()
    leaked = []
    for path, item in document["paths"].items():
        if path.startswith("/v1/admin/"):
            continue
        for method, operation in item.items():
            responses = operation.get("responses", {}) if isinstance(operation, dict) else {}
            if STAFF_ONLY & _referenced(responses, document):
                leaked.append(f"{method.upper()} {path}")
    admin = document["paths"]["/v1/admin/participations"]["get"]["responses"]

    assert leaked == []
    assert STAFF_ONLY <= _referenced(admin, document)


def _referenced(node: Any, document: dict[str, Any], seen: set[str] | None = None) -> set[str]:
    seen = set() if seen is None else seen
    found: set[str] = set()
    if isinstance(node, dict):
        found.update((node.get("properties") or {}).keys())
        reference = node.get("$ref")
        if isinstance(reference, str) and reference not in seen:
            seen.add(reference)
            target: Any = document
            for part in reference.removeprefix("#/").split("/"):
                target = target[part]
            found |= _referenced(target, document, seen)
        for value in node.values():
            found |= _referenced(value, document, seen)
    elif isinstance(node, list):
        for value in node:
            found |= _referenced(value, document, seen)
    return found
