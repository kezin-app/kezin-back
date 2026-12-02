from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.domain.entities import AdminLegalHoldRecord, NewLegalHold
from app.modules.users.domain.interfaces.repositories import LegalHoldRepository
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserLegalHoldModel


def _record(model: UserLegalHoldModel) -> AdminLegalHoldRecord:
    return AdminLegalHoldRecord(
        id=model.id,
        user_id=model.user_id,
        reason=model.reason,
        case_id=model.case_id,
        placed_by=model.placed_by,
        placed_at=model.placed_at,
        released_at=model.released_at,
        released_by=model.released_by,
    )


class SqlAlchemyLegalHoldRepository(LegalHoldRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_legal_hold(self, user_id: UUID, hold: NewLegalHold) -> AdminLegalHoldRecord:
        model = UserLegalHoldModel(
            user_id=user_id,
            reason=hold.reason,
            case_id=hold.case_id,
            placed_by=hold.placed_by,
            placed_at=hold.placed_at,
            scope=hold.scope,
            held_module=hold.held_module,
            held_object_type=hold.held_object_type,
            held_object_ids=list(hold.held_object_ids),
        )
        self._session.add(model)
        await self._session.flush()
        return _record(model)

    async def lock_legal_hold(self, user_id: UUID, hold_id: UUID) -> AdminLegalHoldRecord | None:
        result = await self._session.execute(
            select(UserLegalHoldModel)
            .where(UserLegalHoldModel.id == hold_id, UserLegalHoldModel.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        row = result.scalar_one_or_none()
        return None if row is None else _record(row)

    async def release_legal_hold(self, hold_id: UUID, released_by: UUID, now: datetime) -> None:
        await self._session.execute(
            update(UserLegalHoldModel)
            .where(UserLegalHoldModel.id == hold_id)
            .values(released_at=now, released_by=released_by)
            .execution_options(synchronize_session=False)
        )
