from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, DateTime, and_, func, literal, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.incidents.domain.entities import DeadlineCandidate
from app.modules.incidents.domain.enums import IncidentClassification, IncidentStatus
from app.modules.incidents.domain.rules.authority_deadline import DEADLINE_ALERT_FRACTION
from app.modules.incidents.infrastructure.persistence.sqlalchemy_models import IncidentModel


def _still_counting() -> list[ColumnElement[bool]]:
    """The incidents whose countdown still runs (incidents.md §7; DEC-I7). Repeated in the
    UPDATE's own WHERE, so a close or an authority notice committed between the read and the
    write makes the UPDATE match nothing instead of tripping the closed-incident trigger."""
    return [
        IncidentModel.status != IncidentStatus.CLOSED.value,
        IncidentModel.authority_notified_at.is_(None),
        IncidentModel.classification != IncidentClassification.NOT_PERSONAL_DATA_BREACH.value,
    ]


class SqlAlchemyIncidentDeadlineRepository:
    """The countdown flags of `incidents.flag_deadlines`. Never commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_deadline_candidates(
        self, now: datetime, limit: int
    ) -> Sequence[DeadlineCandidate]:
        # now >= discovered_at + 0.75 * (authority_due_at - discovered_at), in seconds: PostgreSQL
        # multiplies an interval by a number, SQLAlchemy's Interval type does not.
        elapsed = func.extract(
            "epoch", literal(now, DateTime(timezone=True)) - IncidentModel.discovered_at
        )
        window = func.extract("epoch", IncidentModel.authority_due_at - IncidentModel.discovered_at)
        reached_75 = elapsed >= window * DEADLINE_ALERT_FRACTION
        rows = await self._session.execute(
            select(
                IncidentModel.id,
                IncidentModel.incident_number,
                IncidentModel.discovered_at,
                IncidentModel.authority_due_at,
                IncidentModel.alerted_75_at,
                IncidentModel.overdue_alerted_at,
            )
            .where(
                *_still_counting(),
                or_(
                    and_(IncidentModel.alerted_75_at.is_(None), reached_75),
                    and_(
                        IncidentModel.overdue_alerted_at.is_(None),
                        IncidentModel.authority_due_at <= now,
                    ),
                ),
            )
            .order_by(IncidentModel.authority_due_at, IncidentModel.id)
            .limit(limit)
        )
        return [
            DeadlineCandidate(
                id=row.id,
                incident_number=row.incident_number,
                discovered_at=row.discovered_at,
                authority_due_at=row.authority_due_at,
                alerted_75_at=row.alerted_75_at,
                overdue_alerted_at=row.overdue_alerted_at,
            )
            for row in rows
        ]

    async def mark_deadline(
        self,
        incident_id: UUID,
        *,
        alerted_75_at: datetime | None,
        overdue_alerted_at: datetime | None,
    ) -> bool:
        values: dict[str, Any] = {}
        conditions = [IncidentModel.id == incident_id, *_still_counting()]
        if alerted_75_at is not None:
            values["alerted_75_at"] = alerted_75_at
            conditions.append(IncidentModel.alerted_75_at.is_(None))
        if overdue_alerted_at is not None:
            values["overdue_alerted_at"] = overdue_alerted_at
            conditions.append(IncidentModel.overdue_alerted_at.is_(None))
        if not values:
            return False
        marked = await self._session.scalar(
            update(IncidentModel)
            .where(*conditions)
            .values(**values)
            .returning(IncidentModel.id)
            .execution_options(synchronize_session=False)
        )
        return marked is not None
