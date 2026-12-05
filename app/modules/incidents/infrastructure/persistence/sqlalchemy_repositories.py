from collections.abc import Sequence
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination.schemas import SortingMethod
from app.common.pagination.sqlalchemy import apply_sorting
from app.modules.incidents.domain.entities import (
    Incident,
    IncidentListFilter,
    IncidentStep,
    IncidentSummary,
    IncidentUserNotice,
    NewIncident,
    NewIncidentUserNotice,
)
from app.modules.incidents.domain.enums import (
    IncidentClassification,
    IncidentStatus,
    IncidentStepKind,
    NoticeAudience,
    NoticeChannel,
)
from app.modules.incidents.infrastructure.persistence.sqlalchemy_models import (
    IncidentCounterModel,
    IncidentModel,
    IncidentStepModel,
    IncidentUserNoticeModel,
)

LIST_SORT_COLUMNS: Final[dict[str, Any]] = {
    "discovered_at": IncidentModel.discovered_at,
    "authority_due_at": IncidentModel.authority_due_at,
}


class SqlAlchemyIncidentRepository:
    """The incidents tables (`incidents.md` §2). Never commits; the use case owns the
    transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def take_next_sequence(self, year: int) -> int:
        # The upsert takes the row lock of the year (or creates the row) and keeps it until the
        # transaction ends; the counter trigger allows exactly +1.
        statement = (
            insert(IncidentCounterModel)
            .values(year=year, last_value=1)
            .on_conflict_do_update(
                index_elements=[IncidentCounterModel.year],
                set_={"last_value": IncidentCounterModel.last_value + 1},
            )
            .returning(IncidentCounterModel.last_value)
        )
        return int((await self._session.execute(statement)).scalar_one())

    async def insert_incident(self, incident: NewIncident) -> None:
        draft = incident.draft
        self._session.add(
            IncidentModel(
                id=incident.id,
                incident_number=incident.incident_number,
                title=draft.title,
                description=draft.description,
                discovered_at=draft.discovered_at,
                registered_at=incident.registered_at,
                registered_by=incident.registered_by,
                responsible_person=draft.responsible_person,
                systems=list(draft.systems),
                data_categories=list(draft.data_categories),
                subjects_count_estimate=draft.subjects_count_estimate,
                consequences=draft.consequences,
                authority_due_at=incident.authority_due_at,
                status=IncidentStatus.OPEN.value,
                classification=IncidentClassification.UNDETERMINED.value,
            )
        )
        await self._session.flush()

    async def get_incident(self, incident_id: UUID) -> Incident | None:
        model = await self._session.get(IncidentModel, incident_id, populate_existing=True)
        return _incident(model) if model is not None else None

    async def get_incident_for_update(self, incident_id: UUID) -> Incident | None:
        model = await self._session.scalar(
            select(IncidentModel)
            .where(IncidentModel.id == incident_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return _incident(model) if model is not None else None

    async def insert_step(self, step: IncidentStep) -> None:
        self._session.add(
            IncidentStepModel(
                id=step.id,
                incident_id=step.incident_id,
                kind=step.kind.value,
                done_at=step.done_at,
                note=step.note,
                evidence_ref=step.evidence_ref,
                classification=(
                    step.classification.value if step.classification is not None else None
                ),
                recorded_by=step.recorded_by,
                recorded_at=step.recorded_at,
            )
        )
        await self._session.flush()

    async def update_lifecycle(
        self,
        incident_id: UUID,
        *,
        status: IncidentStatus,
        classification: IncidentClassification | None,
        authority_notified_at: datetime | None,
        users_notified_at: datetime | None = None,
    ) -> None:
        values: dict[str, Any] = {"status": status.value}
        if classification is not None:
            values["classification"] = classification.value
        if authority_notified_at is not None:
            values["authority_notified_at"] = authority_notified_at
        if users_notified_at is not None:
            values["users_notified_at"] = users_notified_at
        await self._session.execute(
            update(IncidentModel).where(IncidentModel.id == incident_id).values(**values)
        )

    async def insert_user_notice(self, notice: NewIncidentUserNotice) -> None:
        self._session.add(
            IncidentUserNoticeModel(
                id=notice.id,
                incident_id=notice.incident_id,
                audience=notice.audience.value,
                user_ids=list(notice.user_ids),
                recipients_count=notice.recipients_count,
                channels=[channel.value for channel in notice.channels],
                texts={"ru": notice.texts.ru, "kk": notice.texts.kk, "en": notice.texts.en},
                sent_at=notice.sent_at,
                sent_by=notice.sent_by,
            )
        )
        await self._session.flush()

    async def list_steps(self, incident_id: UUID) -> Sequence[IncidentStep]:
        rows = await self._session.scalars(
            select(IncidentStepModel)
            .where(IncidentStepModel.incident_id == incident_id)
            .order_by(IncidentStepModel.recorded_at, IncidentStepModel.id)
        )
        return [_step(row) for row in rows]

    async def list_user_notices(self, incident_id: UUID) -> Sequence[IncidentUserNotice]:
        rows = await self._session.execute(
            select(
                IncidentUserNoticeModel.id,
                IncidentUserNoticeModel.incident_id,
                IncidentUserNoticeModel.audience,
                IncidentUserNoticeModel.recipients_count,
                IncidentUserNoticeModel.channels,
                IncidentUserNoticeModel.sent_at,
                IncidentUserNoticeModel.sent_by,
            )
            .where(IncidentUserNoticeModel.incident_id == incident_id)
            .order_by(IncidentUserNoticeModel.sent_at, IncidentUserNoticeModel.id)
        )
        return [
            IncidentUserNotice(
                id=row.id,
                incident_id=row.incident_id,
                audience=NoticeAudience(row.audience),
                recipients_count=row.recipients_count,
                channels=tuple(NoticeChannel(channel) for channel in row.channels),
                sent_at=row.sent_at,
                sent_by=row.sent_by,
            )
            for row in rows
        ]

    async def list_page(
        self,
        incident_filter: IncidentListFilter,
        *,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[Sequence[IncidentSummary], int]:
        conditions = []
        if incident_filter.status is not None:
            conditions.append(IncidentModel.status == incident_filter.status.value)
        statement = apply_sorting(
            select(IncidentModel).where(*conditions),
            sort_key=sort_key,
            sorting_method=sorting_method,
            sort_columns=LIST_SORT_COLUMNS,
        ).order_by(IncidentModel.incident_number.desc())
        rows = await self._session.scalars(statement.offset(offset).limit(limit))
        total = await self._session.scalar(
            select(func.count()).select_from(IncidentModel).where(*conditions)
        )
        items = [
            IncidentSummary(
                id=row.id,
                incident_number=row.incident_number,
                status=IncidentStatus(row.status),
                classification=IncidentClassification(row.classification),
                discovered_at=row.discovered_at,
                authority_due_at=row.authority_due_at,
                authority_notified_at=row.authority_notified_at,
                title=row.title,
                closed_at=row.closed_at,
            )
            for row in rows
        ]
        return items, int(total or 0)

    async def close_incident(
        self,
        incident_id: UUID,
        *,
        root_cause: str,
        fix: str,
        not_breach_justification: str | None,
        closed_at: datetime,
        closed_by: UUID,
    ) -> None:
        await self._session.execute(
            update(IncidentModel)
            .where(IncidentModel.id == incident_id)
            .values(
                status=IncidentStatus.CLOSED.value,
                root_cause=root_cause,
                fix=fix,
                not_breach_justification=not_breach_justification,
                closed_at=closed_at,
                closed_by=closed_by,
            )
        )


def _incident(model: IncidentModel) -> Incident:
    return Incident(
        id=model.id,
        incident_number=model.incident_number,
        title=model.title,
        description=model.description,
        discovered_at=model.discovered_at,
        registered_at=model.registered_at,
        registered_by=model.registered_by,
        responsible_person=model.responsible_person,
        systems=tuple(model.systems),
        data_categories=tuple(model.data_categories),
        subjects_count_estimate=model.subjects_count_estimate,
        consequences=model.consequences,
        authority_due_at=model.authority_due_at,
        status=IncidentStatus(model.status),
        classification=IncidentClassification(model.classification),
        alerted_75_at=model.alerted_75_at,
        overdue_alerted_at=model.overdue_alerted_at,
        authority_notified_at=model.authority_notified_at,
        users_notified_at=model.users_notified_at,
        root_cause=model.root_cause,
        fix=model.fix,
        not_breach_justification=model.not_breach_justification,
        closed_at=model.closed_at,
        closed_by=model.closed_by,
    )


def _step(model: IncidentStepModel) -> IncidentStep:
    return IncidentStep(
        id=model.id,
        incident_id=model.incident_id,
        kind=IncidentStepKind(model.kind),
        done_at=model.done_at,
        note=model.note,
        evidence_ref=model.evidence_ref,
        classification=(
            IncidentClassification(model.classification)
            if model.classification is not None
            else None
        ),
        recorded_by=model.recorded_by,
        recorded_at=model.recorded_at,
    )
