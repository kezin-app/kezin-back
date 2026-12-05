from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.incidents.domain.enums import IncidentStatus
from app.modules.incidents.infrastructure.persistence.sqlalchemy_models import (
    IncidentModel,
    IncidentUserNoticeModel,
)


class SqlAlchemyNoticeRecipientRepository:
    """The D-27 erasure of notice recipients. Never commits. The notice trigger allows exactly
    this UPDATE shape: `user_ids` emptied, every other column unchanged."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def erase_recipients(self, closed_before: datetime, limit: int) -> int:
        batch = (
            select(IncidentUserNoticeModel.id)
            .join(IncidentModel, IncidentModel.id == IncidentUserNoticeModel.incident_id)
            .where(
                IncidentModel.status == IncidentStatus.CLOSED.value,
                IncidentModel.closed_at < closed_before,
                func.cardinality(IncidentUserNoticeModel.user_ids) > 0,
            )
            .order_by(IncidentUserNoticeModel.id)
            .limit(limit)
            .scalar_subquery()
        )
        erased = await self._session.scalars(
            update(IncidentUserNoticeModel)
            .where(
                IncidentUserNoticeModel.id.in_(batch),
                func.cardinality(IncidentUserNoticeModel.user_ids) > 0,
            )
            .values(user_ids=[])
            .returning(IncidentUserNoticeModel.id)
            .execution_options(synchronize_session=False)
        )
        return len(erased.all())
