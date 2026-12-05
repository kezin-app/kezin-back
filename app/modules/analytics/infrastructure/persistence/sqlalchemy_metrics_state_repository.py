from datetime import datetime
from typing import Final

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import MetricsStateModel

_STATE_ID: Final = 1


class SqlAlchemyMetricsStateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def set_last_recalculated_at(self, at: datetime) -> None:
        # The migration inserts the single row; the upsert keeps a database without it working.
        statement = insert(MetricsStateModel).values(id=_STATE_ID, last_recalculated_at=at)
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[MetricsStateModel.id], set_={"last_recalculated_at": at}
            )
        )

    async def get_last_recalculated_at(self) -> datetime | None:
        value: datetime | None = await self._session.scalar(
            select(MetricsStateModel.last_recalculated_at).where(MetricsStateModel.id == _STATE_ID)
        )
        return value
