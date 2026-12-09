"""Incident request schemas refuse text PostgreSQL cannot store (story 23-8, deferred from stories
23-3, 23-5 and 23-6): a NUL character in any text field is a validation error
(422 `VALIDATION_FAILED`), not a failing insert (500). Pydantic already refuses invalid Unicode."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from app.modules.incidents.api.schemas import (
    AdminIncidentCloseRequest,
    AdminIncidentCreateRequest,
    AdminIncidentStepCreateRequest,
    AdminIncidentUserNoticeRequest,
)

NUL = "\x00"


def _create(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": "Leaked export",
        "description": "Export link reached by a third party",
        "discovered_at": datetime.now(UTC) - timedelta(hours=3),
        "responsible_person": "Responsible Person",
        "systems": ["backend"],
        "data_categories": ["phone"],
        "subjects_count_estimate": 12,
        "consequences": "Phones exposed",
    }
    body.update(overrides)
    return body


def _step(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "kind": "contain",
        "done_at": datetime.now(UTC) - timedelta(minutes=5),
        "note": "Link revoked",
        "evidence_ref": "ticket-42",
        "classification": None,
    }
    body.update(overrides)
    return body


def _notice(**texts: str) -> dict[str, Any]:
    return {
        "audience": "all_active_users",
        "user_ids": [],
        "channels": ["in_app"],
        "texts": {"ru": "Текст", "kk": "Мәтін", "en": "Text", **texts},
    }


def _close(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "root_cause": "Public link",
        "fix": "Links expire",
        "not_breach_justification": "No personal data",
    }
    body.update(overrides)
    return body


CASES: list[tuple[type[BaseModel], dict[str, Any]]] = [
    (AdminIncidentCreateRequest, _create(title=f"Leak{NUL}ed")),
    (AdminIncidentCreateRequest, _create(description=f"Export link{NUL} reached")),
    (AdminIncidentCreateRequest, _create(responsible_person=f"Re{NUL}sp")),
    (AdminIncidentCreateRequest, _create(systems=["backend", f"s3{NUL}"])),
    (AdminIncidentCreateRequest, _create(data_categories=[f"pho{NUL}ne"])),
    (AdminIncidentCreateRequest, _create(consequences=f"Phones{NUL}")),
    (AdminIncidentStepCreateRequest, _step(note=f"Link{NUL}")),
    (AdminIncidentStepCreateRequest, _step(evidence_ref=f"ticket{NUL}")),
    (AdminIncidentUserNoticeRequest, _notice(ru=f"Текст{NUL}")),
    (AdminIncidentUserNoticeRequest, _notice(kk=f"Мәтін{NUL}")),
    (AdminIncidentUserNoticeRequest, _notice(en=f"Text{NUL}")),
    (AdminIncidentCloseRequest, _close(root_cause=f"Public{NUL} link")),
    (AdminIncidentCloseRequest, _close(fix=f"Links{NUL} expire")),
    (AdminIncidentCloseRequest, _close(not_breach_justification=f"No{NUL}")),
]


@pytest.mark.parametrize(("schema", "body"), CASES)
def test_unstorable_text_is_a_validation_error(
    schema: type[BaseModel], body: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError) as caught:
        schema.model_validate(body)

    [error] = caught.value.errors()
    assert error["type"] == "value_error"


@pytest.mark.parametrize(
    ("schema", "body"),
    [
        (AdminIncidentCreateRequest, _create(consequences=None, data_categories=[])),
        (AdminIncidentStepCreateRequest, _step(note=None, evidence_ref=None)),
        (AdminIncidentUserNoticeRequest, _notice()),
        (AdminIncidentCloseRequest, _close(not_breach_justification=None)),
    ],
)
def test_storable_and_absent_texts_pass(schema: type[BaseModel], body: dict[str, Any]) -> None:
    schema.model_validate(body)


@pytest.mark.parametrize("field", ["root_cause", "fix"])
@pytest.mark.parametrize("blank", ["     ", " \t\n  "])
def test_a_close_text_of_only_whitespace_is_a_validation_error(field: str, blank: str) -> None:
    with pytest.raises(ValidationError):
        AdminIncidentCloseRequest.model_validate(_close(**{field: blank}))
