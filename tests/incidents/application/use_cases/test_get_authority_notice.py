"""`GetAuthorityNoticeUseCase` (story 23-4; BRQ-13 S5 step 2, R10): read-only, measures from the
steps, notices in send order, operator from settings."""

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.modules.incidents.application.dto import IncidentOperator
from app.modules.incidents.application.use_cases.get_authority_notice import (
    GetAuthorityNoticeUseCase,
)
from app.modules.incidents.domain.entities import Incident, IncidentStep, IncidentUserNotice
from app.modules.incidents.domain.enums import (
    IncidentClassification,
    IncidentStatus,
    IncidentStepKind,
    NoticeAudience,
    NoticeChannel,
)
from app.modules.incidents.domain.exceptions import IncidentNotFoundError

NOW = datetime(2026, 11, 26, 4, 0, tzinfo=UTC)
DISCOVERED = datetime(2026, 11, 25, 5, 0, tzinfo=UTC)
OPERATOR = IncidentOperator(name="Operator Name", contact="operator@example.com")


def _incident(incident_id: UUID) -> Incident:
    return Incident(
        id=incident_id,
        incident_number="INC-2026-001",
        title="Leaked export",
        description="Export link reached by a third party",
        discovered_at=DISCOVERED,
        registered_at=DISCOVERED,
        registered_by=uuid4(),
        responsible_person="Responsible Person",
        systems=("backend",),
        data_categories=("phone",),
        subjects_count_estimate=3,
        consequences=None,
        authority_due_at=DISCOVERED + timedelta(days=1),
        status=IncidentStatus.USERS_NOTIFIED,
        classification=IncidentClassification.PERSONAL_DATA_BREACH,
        alerted_75_at=None,
        overdue_alerted_at=None,
        authority_notified_at=None,
        users_notified_at=DISCOVERED + timedelta(hours=4),
        root_cause=None,
        fix=None,
        not_breach_justification=None,
        closed_at=None,
        closed_by=None,
    )


def _step(incident_id: UUID, kind: IncidentStepKind, hours: int, note: str) -> IncidentStep:
    done_at = DISCOVERED + timedelta(hours=hours)
    return IncidentStep(
        id=uuid4(),
        incident_id=incident_id,
        kind=kind,
        done_at=done_at,
        note=note,
        evidence_ref=None,
        classification=None,
        recorded_by=uuid4(),
        recorded_at=done_at,
    )


def _notice(incident_id: UUID, hours: int, count: int) -> IncidentUserNotice:
    return IncidentUserNotice(
        id=uuid4(),
        incident_id=incident_id,
        audience=NoticeAudience.LISTED_USERS,
        recipients_count=count,
        channels=(NoticeChannel.IN_APP,),
        sent_at=DISCOVERED + timedelta(hours=hours),
        sent_by=uuid4(),
    )


class IncidentRepositoryFake:
    def __init__(
        self,
        incident: Incident | None,
        steps: Sequence[IncidentStep] = (),
        notices: Sequence[IncidentUserNotice] = (),
    ) -> None:
        self.incident = incident
        self.steps = steps
        self.notices = notices
        self.calls: list[str] = []

    async def get_incident(self, incident_id: UUID) -> Incident | None:
        self.calls.append("get_incident")
        return self.incident

    async def list_steps(self, incident_id: UUID) -> Sequence[IncidentStep]:
        self.calls.append("list_steps")
        return self.steps

    async def list_user_notices(self, incident_id: UUID) -> Sequence[IncidentUserNotice]:
        self.calls.append("list_user_notices")
        return self.notices

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"the notice must not call {name}")


def _use_case(repository: IncidentRepositoryFake) -> GetAuthorityNoticeUseCase:
    return GetAuthorityNoticeUseCase(repository, OPERATOR, clock=lambda: NOW)  # type: ignore[arg-type]


def test_the_notice_carries_the_operator_measures_and_notices_in_time_order() -> None:
    incident_id = uuid4()
    repository = IncidentRepositoryFake(
        _incident(incident_id),
        steps=[
            _step(incident_id, IncidentStepKind.REMEDIATE, 5, "Bucket policy fixed"),
            _step(incident_id, IncidentStepKind.NOTE, 2, "Internal note"),
            _step(incident_id, IncidentStepKind.CONTAIN, 1, "Link revoked"),
            _step(incident_id, IncidentStepKind.DOCUMENT, 6, "Register entry"),
        ],
        notices=[_notice(incident_id, 4, 2), _notice(incident_id, 3, 1)],
    )

    notice = asyncio.run(_use_case(repository).execute(incident_id))

    assert notice.incident_id == incident_id
    assert (notice.operator_name, notice.operator_contact) == (OPERATOR.name, OPERATOR.contact)
    assert notice.generated_at == NOW
    assert "1. Оператор: Operator Name; контакты: operator@example.com." in notice.text_ru
    measures = notice.text_ru.split("8. Принятые меры:\n")[1].split("\n9.")[0]
    assert measures.splitlines() == [
        "- 25.11.2026 11:00: локализация инцидента; Link revoked",
        "- 25.11.2026 15:00: устранение причин и последствий; Bucket policy fixed",
    ]
    assert "Internal note" not in notice.text_ru
    assert notice.text_ru.endswith(
        "- 25.11.2026 13:00: в приложении; получателей: 1.\n"
        "- 25.11.2026 14:00: в приложении; получателей: 2."
    )
    assert "Operator Name" in notice.text_kk
    assert repository.calls == ["get_incident", "list_steps", "list_user_notices"]


def test_an_unknown_incident_is_not_found() -> None:
    repository = IncidentRepositoryFake(None)

    with pytest.raises(IncidentNotFoundError):
        asyncio.run(_use_case(repository).execute(uuid4()))
    assert repository.calls == ["get_incident"]
