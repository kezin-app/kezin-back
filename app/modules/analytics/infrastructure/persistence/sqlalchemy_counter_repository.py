from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.domain.entities import CounterIncrement
from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import DailyCounterModel

_NIL_UUID = "00000000-0000-0000-0000-000000000000"

# The expressions of `uq_analytics_daily_counters_dims`, so ON CONFLICT infers that index.
# Typed `Any`: the stubs accept only columns although SQLAlchemy takes index expressions here.
_CONFLICT_TARGET: list[Any] = [
    DailyCounterModel.day,
    DailyCounterModel.name,
    text("coalesce(platform, '')"),
    text("coalesce(app_version, '')"),
    text("coalesce(screen, '')"),
    text(f"coalesce(category_id, '{_NIL_UUID}'::uuid)"),
    text("coalesce(event_type, '')"),
]


class SqlAlchemyCounterRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_counts(
        self, increments: Sequence[CounterIncrement], *, updated_at: datetime
    ) -> None:
        # One statement per key, in the caller's order: concurrent batches sorted the same way
        # take the row locks in the same order and cannot deadlock.
        for increment in increments:
            key = increment.key
            statement = insert(DailyCounterModel).values(
                day=key.day,
                name=key.name.value,
                platform=key.platform.value if key.platform else None,
                app_version=key.app_version,
                screen=key.screen,
                category_id=key.category_id,
                event_type=key.event_type.value if key.event_type else None,
                count=increment.count,
                updated_at=updated_at,
            )
            await self._session.execute(
                statement.on_conflict_do_update(
                    index_elements=_CONFLICT_TARGET,
                    set_={
                        "count": DailyCounterModel.count + statement.excluded.count,
                        "updated_at": statement.excluded.updated_at,
                    },
                )
            )
