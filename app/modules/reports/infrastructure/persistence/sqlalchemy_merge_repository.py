from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ReportCaseGroupModel,
    ReportCaseModel,
)

C = ReportCaseModel


class SqlAlchemyMergeRepository:
    """Re-attribution of a merged account's cases, in the caller's transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def reattribute(self, provisional_user_id: UUID, merged_into_user_id: UUID) -> int:
        moved = 0
        reporter_cases = (
            (
                await self._session.execute(
                    select(C.id).where(C.reporter_user_id == provisional_user_id).with_for_update()
                )
            )
            .scalars()
            .all()
        )
        for case_id in reporter_cases:
            try:
                async with self._session.begin_nested():
                    await self._session.execute(
                        update(C)
                        .where(C.id == case_id)
                        .values(reporter_user_id=merged_into_user_id)
                    )
                    await self._session.flush()
            except IntegrityError:
                # The target already has an open report of the same target and category.
                continue
            moved += 1
        await self._session.execute(
            update(C)
            .where(C.target_owner_user_id == provisional_user_id)
            .values(target_owner_user_id=merged_into_user_id)
        )
        await self._session.execute(
            update(ReportCaseGroupModel)
            .where(ReportCaseGroupModel.subject_user_id == provisional_user_id)
            .values(subject_user_id=merged_into_user_id)
        )
        return moved
