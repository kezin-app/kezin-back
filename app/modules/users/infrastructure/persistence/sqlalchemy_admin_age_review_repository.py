from collections.abc import Sequence
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.common.pagination.schemas import SortingMethod
from app.common.pagination.sqlalchemy import apply_sorting
from app.modules.users.domain.entities import AdminAgeReviewRecord, AgeReviewDecision
from app.modules.users.domain.enums import AgeReviewStatus
from app.modules.users.domain.interfaces.repositories import AdminAgeReviewRepository
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAgeReviewModel,
    UserIdentityFlagModel,
)

# Sort keys of `admin_users_list_age_reviews` (users.admin.yaml); any other key is
# INVALID_SORT_KEY.
_AGE_REVIEW_SORT_COLUMNS = {"created_at": UserAgeReviewModel.created_at}


def _record(review: UserAgeReviewModel, flag: UserIdentityFlagModel) -> AdminAgeReviewRecord:
    return AdminAgeReviewRecord(
        id=review.id,
        flag_id=review.flag_id,
        status=AgeReviewStatus(review.status),
        first_date_of_birth=flag.first_date_of_birth,
        attempted_date_of_birth=review.attempted_date_of_birth,
        flagged_until=flag.flagged_until,
        created_at=review.created_at,
        decided_at=review.decided_at,
        decided_by=review.decided_by,
        decision_note=review.decision_note,
    )


class SqlAlchemyAdminAgeReviewRepository(AdminAgeReviewRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_age_reviews(
        self,
        status: AgeReviewStatus | None,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[AdminAgeReviewRecord], int]:
        conditions = [] if status is None else [UserAgeReviewModel.status == status.value]
        statement = cast(
            "Select[Any]",
            select(UserAgeReviewModel, UserIdentityFlagModel)
            .join(UserIdentityFlagModel, UserIdentityFlagModel.id == UserAgeReviewModel.flag_id)
            .where(*conditions),
        )
        ordered = apply_sorting(
            statement,
            sort_key=sort_key,
            sorting_method=sorting_method,
            sort_columns=_AGE_REVIEW_SORT_COLUMNS,
        )
        tie_breaker = (
            UserAgeReviewModel.id.asc()
            if sorting_method is SortingMethod.ASC
            else UserAgeReviewModel.id.desc()
        )
        result = await self._session.execute(
            ordered.order_by(tie_breaker).offset(offset).limit(limit)
        )
        total = await self._session.scalar(
            select(func.count()).select_from(UserAgeReviewModel).where(*conditions)
        )
        return [_record(review, flag) for review, flag in result.all()], int(total or 0)

    async def lock_age_review(self, review_id: UUID) -> AdminAgeReviewRecord | None:
        result = await self._session.execute(
            select(UserAgeReviewModel, UserIdentityFlagModel)
            .join(UserIdentityFlagModel, UserIdentityFlagModel.id == UserAgeReviewModel.flag_id)
            .where(UserAgeReviewModel.id == review_id)
            .with_for_update(of=UserAgeReviewModel)
            .execution_options(populate_existing=True)
        )
        row = result.one_or_none()
        return None if row is None else _record(row[0], row[1])

    async def decide_age_review(self, review_id: UUID, decision: AgeReviewDecision) -> None:
        await self._session.execute(
            update(UserAgeReviewModel)
            .where(UserAgeReviewModel.id == review_id)
            .values(
                status=decision.status.value,
                decided_at=decision.decided_at,
                decided_by=decision.decided_by,
                decision_note=decision.note,
            )
            .execution_options(synchronize_session=False)
        )

    async def end_flag(self, flag_id: UUID, now: datetime) -> None:
        await self._session.execute(
            update(UserIdentityFlagModel)
            .where(UserIdentityFlagModel.id == flag_id)
            .values(flagged_until=now)
            .execution_options(synchronize_session=False)
        )
