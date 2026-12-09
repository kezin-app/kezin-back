from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.invitations.domain.entities import PrivateLink
from app.modules.invitations.domain.enums import ExpiredReason, PrivateLinkStatus
from app.modules.invitations.domain.exceptions import PrivateLinkAlreadyActiveError
from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import (
    PrivateLinkModel,
    PrivateLinkRedemptionModel,
)

ACTIVE_LINK_INDEX = "uq_private_links_event_active"


def link_from_model(model: PrivateLinkModel) -> PrivateLink:
    return PrivateLink(
        id=model.id,
        event_id=model.event_id,
        status=PrivateLinkStatus(model.status),
        expires_at=model.expires_at,
        max_uses=model.max_uses,
        uses_count=model.uses_count,
        created_by=model.created_by,
        created_at=model.created_at,
        ended_at=model.ended_at,
        expired_reason=None
        if model.expired_reason is None
        else ExpiredReason(model.expired_reason),
        replaced_by_id=model.replaced_by_id,
    )


class SqlAlchemyPrivateLinkRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, link_id: UUID, *, for_update: bool = False) -> PrivateLink | None:
        statement = select(PrivateLinkModel).where(PrivateLinkModel.id == link_id)
        if for_update:
            statement = statement.with_for_update()
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else link_from_model(model)

    async def record_redemption(
        self, *, link_id: UUID, user_id: UUID, event_id: UUID, now: datetime
    ) -> None:
        await self._session.execute(
            insert(PrivateLinkRedemptionModel)
            .values(private_link_id=link_id, user_id=user_id, event_id=event_id, redeemed_at=now)
            .on_conflict_do_nothing(index_elements=["private_link_id", "user_id"])
        )

    async def delete_redemptions_of_user(self, user_id: UUID) -> int:
        result = await self._session.execute(
            delete(PrivateLinkRedemptionModel).where(PrivateLinkRedemptionModel.user_id == user_id)
        )
        return result.rowcount  # type: ignore[attr-defined]

    async def get_redeemed_active_link(self, event_id: UUID, user_id: UUID) -> PrivateLink | None:
        model = (
            await self._session.execute(
                select(PrivateLinkModel)
                .join(
                    PrivateLinkRedemptionModel,
                    PrivateLinkRedemptionModel.private_link_id == PrivateLinkModel.id,
                )
                .where(
                    PrivateLinkModel.event_id == event_id,
                    PrivateLinkModel.status == PrivateLinkStatus.ACTIVE.value,
                    PrivateLinkRedemptionModel.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        return None if model is None else link_from_model(model)

    async def is_use_counted(self, link_id: UUID, user_id: UUID) -> bool | None:
        counted_at = (
            await self._session.execute(
                select(
                    PrivateLinkRedemptionModel.join_counted_at, PrivateLinkRedemptionModel.user_id
                )
                .where(
                    PrivateLinkRedemptionModel.private_link_id == link_id,
                    PrivateLinkRedemptionModel.user_id == user_id,
                )
                .with_for_update()
            )
        ).one_or_none()
        return None if counted_at is None else counted_at[0] is not None

    async def count_use(self, link_id: UUID, user_id: UUID, *, now: datetime) -> PrivateLink:
        await self._session.execute(
            update(PrivateLinkRedemptionModel)
            .where(
                PrivateLinkRedemptionModel.private_link_id == link_id,
                PrivateLinkRedemptionModel.user_id == user_id,
            )
            .values(join_counted_at=now)
        )
        await self._session.execute(
            update(PrivateLinkModel)
            .where(PrivateLinkModel.id == link_id)
            .values(uses_count=PrivateLinkModel.uses_count + 1)
        )
        model = await self._session.get_one(PrivateLinkModel, link_id, populate_existing=True)
        if model.max_uses is not None and model.uses_count >= model.max_uses:
            model.status = PrivateLinkStatus.EXPIRED.value
            model.expired_reason = ExpiredReason.MAX_USES.value
            model.ended_at = now
            await self._session.flush()
        return link_from_model(model)

    async def get_active_by_event(
        self, event_id: UUID, *, for_update: bool = False
    ) -> PrivateLink | None:
        statement = select(PrivateLinkModel).where(
            PrivateLinkModel.event_id == event_id,
            PrivateLinkModel.status == PrivateLinkStatus.ACTIVE.value,
        )
        if for_update:
            statement = statement.with_for_update()
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else link_from_model(model)

    async def create(
        self,
        *,
        event_id: UUID,
        created_by: UUID,
        expires_at: datetime | None,
        max_uses: int | None,
        now: datetime,
    ) -> PrivateLink:
        model = PrivateLinkModel(
            event_id=event_id,
            created_by=created_by,
            expires_at=expires_at,
            max_uses=max_uses,
            created_at=now,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(model)
                await self._session.flush()
        except IntegrityError as error:
            # asyncpg's `UniqueViolationError` is the cause of the DBAPI wrapper SQLAlchemy raises.
            driver_error = getattr(error.orig, "__cause__", None)
            if getattr(driver_error, "constraint_name", None) == ACTIVE_LINK_INDEX:
                raise PrivateLinkAlreadyActiveError from error
            raise
        await self._session.refresh(model)
        return link_from_model(model)

    async def update_limits(
        self, link_id: UUID, *, expires_at: datetime | None, max_uses: int | None
    ) -> PrivateLink:
        await self._session.execute(
            update(PrivateLinkModel)
            .where(PrivateLinkModel.id == link_id)
            .values(expires_at=expires_at, max_uses=max_uses)
        )
        model = await self._session.get_one(PrivateLinkModel, link_id, populate_existing=True)
        return link_from_model(model)

    async def end(
        self,
        link_id: UUID,
        *,
        status: PrivateLinkStatus,
        ended_at: datetime,
        expired_reason: ExpiredReason | None = None,
        replaced_by_id: UUID | None = None,
    ) -> None:
        await self._session.execute(
            update(PrivateLinkModel)
            .where(PrivateLinkModel.id == link_id)
            .values(
                status=status.value,
                ended_at=ended_at,
                expired_reason=None if expired_reason is None else expired_reason.value,
                replaced_by_id=replaced_by_id,
            )
        )
