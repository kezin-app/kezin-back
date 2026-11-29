from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    delete,
    exists,
    select,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.domain.entities import (
    AgeReview,
    IdentityFlag,
    NewIdentityFlag,
)
from app.modules.users.domain.enums import (
    AgeReviewStatus,
    IdentityFlagReason,
)
from app.modules.users.domain.interfaces.repositories import (
    IdentityFlagRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAgeReviewModel,
    UserIdentityFlagModel,
)


def _identity_flag_entity(model: UserIdentityFlagModel) -> IdentityFlag:
    return IdentityFlag(
        id=model.id,
        identity_hash=model.identity_hash,
        reason=IdentityFlagReason(model.reason),
        flagged_until=model.flagged_until,
        first_date_of_birth=model.first_date_of_birth,
        user_id=model.user_id,
        created_at=model.created_at,
    )


def _age_review_entity(model: UserAgeReviewModel) -> AgeReview:
    return AgeReview(
        id=model.id,
        flag_id=model.flag_id,
        identity_hash=model.identity_hash,
        attempted_date_of_birth=model.attempted_date_of_birth,
        status=AgeReviewStatus(model.status),
        created_at=model.created_at,
    )


class SqlAlchemyIdentityFlagRepository(IdentityFlagRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_active_flag(self, identity_hash: str, now: datetime) -> IdentityFlag | None:
        result = await self._session.execute(
            select(UserIdentityFlagModel)
            .where(
                UserIdentityFlagModel.identity_hash == identity_hash,
                UserIdentityFlagModel.flagged_until > now,
            )
            .order_by(UserIdentityFlagModel.flagged_until.desc(), UserIdentityFlagModel.id)
            .limit(1)
        )
        row = result.scalar_one_or_none()
        return _identity_flag_entity(row) if row is not None else None

    async def insert_flag(self, flag: NewIdentityFlag, now: datetime) -> IdentityFlag:
        result = await self._session.execute(
            insert(UserIdentityFlagModel)
            .values(
                id=uuid4(),
                identity_hash=flag.identity_hash,
                reason=flag.reason.value,
                flagged_until=flag.flagged_until,
                first_date_of_birth=flag.first_date_of_birth,
                user_id=flag.user_id,
                created_at=now,
            )
            .returning(UserIdentityFlagModel)
        )
        return _identity_flag_entity(result.scalar_one())

    async def insert_age_review(
        self, flag: IdentityFlag, attempted_date_of_birth: date, now: datetime
    ) -> AgeReview:
        result = await self._session.execute(
            insert(UserAgeReviewModel)
            .values(
                id=uuid4(),
                flag_id=flag.id,
                identity_hash=flag.identity_hash,
                attempted_date_of_birth=attempted_date_of_birth,
                status=AgeReviewStatus.OPEN.value,
                created_at=now,
            )
            .returning(UserAgeReviewModel)
        )
        return _age_review_entity(result.scalar_one())

    async def has_open_age_review(self, flag_id: UUID, attempted_date_of_birth: date) -> bool:
        result = await self._session.execute(
            select(
                exists().where(
                    UserAgeReviewModel.flag_id == flag_id,
                    UserAgeReviewModel.attempted_date_of_birth == attempted_date_of_birth,
                    UserAgeReviewModel.status == AgeReviewStatus.OPEN.value,
                )
            )
        )
        return bool(result.scalar_one())

    async def delete_age_reviews_decided_before(self, cutoff: datetime) -> int:
        result = await self._session.execute(
            delete(UserAgeReviewModel)
            .where(
                UserAgeReviewModel.decided_at.is_not(None),
                UserAgeReviewModel.decided_at < cutoff,
            )
            .returning(UserAgeReviewModel.id)
        )
        return len(result.scalars().all())

    async def delete_unreviewed_flags_expired_by(self, now: datetime) -> int:
        result = await self._session.execute(
            delete(UserIdentityFlagModel)
            .where(
                UserIdentityFlagModel.flagged_until <= now,
                ~exists().where(UserAgeReviewModel.flag_id == UserIdentityFlagModel.id),
            )
            .returning(UserIdentityFlagModel.id)
        )
        return len(result.scalars().all())
