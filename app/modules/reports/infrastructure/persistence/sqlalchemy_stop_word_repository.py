from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.domain.entities import StopWordFingerprint, StopWordTerm
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import StopWordModel

S = StopWordModel


class SqlAlchemyStopWordRepository:
    """Read side of the stop-word list, in the caller's transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_active(self) -> Sequence[StopWordTerm]:
        rows = await self._session.execute(
            select(S).where(S.archived_at.is_(None)).order_by(S.added_at, S.id)
        )
        return [
            StopWordTerm(
                id=row.id,
                term=row.term,
                normalized_term=row.normalized_term,
                language=row.language,
                severity=row.severity,
            )
            for row in rows.scalars()
        ]

    async def fingerprint(self) -> StopWordFingerprint:
        changed = func.max(
            func.greatest(
                S.added_at,
                func.coalesce(S.updated_at, S.added_at),
                func.coalesce(S.archived_at, S.added_at),
            )
        )
        row = (
            await self._session.execute(
                select(
                    func.count(),
                    func.count().filter(S.archived_at.is_(None)),
                    changed,
                )
            )
        ).one()
        return StopWordFingerprint(rows=row[0], active=row[1], changed_at=row[2])
