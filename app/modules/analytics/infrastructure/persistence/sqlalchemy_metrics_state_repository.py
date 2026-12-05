from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import MetricsStateModel


class SqlAlchemyMetricsStateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_last_recalculated_at(self) -> datetime | None:
        value: datetime | None = await self._session.scalar(
            select(MetricsStateModel.last_recalculated_at).where(MetricsStateModel.id == 1)
        )
        return value
