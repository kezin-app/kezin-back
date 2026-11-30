from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.domain.rules.case_number import case_number_year, format_case_number

_ALLOCATE = text(
    "INSERT INTO report_case_counter (year, last_value) VALUES (:year, 1) "
    "ON CONFLICT (year) DO UPDATE SET last_value = report_case_counter.last_value + 1 "
    "RETURNING last_value"
)


class SqlAlchemyCaseNumberRepository:
    """Allocates case numbers from `report_case_counter` in the caller's transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def allocate(self, created_at: datetime) -> str:
        year = case_number_year(created_at)
        value = (await self._session.execute(_ALLOCATE, {"year": year})).scalar_one()
        return format_case_number(year, value)
