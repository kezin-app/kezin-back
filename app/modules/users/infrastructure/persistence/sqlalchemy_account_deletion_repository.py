from collections.abc import Sequence
from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    literal,
    null,
    select,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.domain.entities import (
    AccountDeletion,
    HeldScope,
    LegalHold,
    NewAccountDeletion,
)
from app.modules.users.domain.enums import (
    DeletionReason,
    DeletionSource,
    DeletionStatus,
)
from app.modules.users.domain.interfaces.repositories import (
    AccountDeletionRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserDeletionModel,
    UserLegalHoldModel,
    UserModel,
)


def _deletion_entity(model: UserDeletionModel) -> AccountDeletion:
    return AccountDeletion(
        id=model.id,
        user_id=model.user_id,
        source=DeletionSource(model.source),
        reason=DeletionReason(model.reason),
        requested_at=model.requested_at,
        verified_at=model.verified_at,
        sign_in_blocked_at=model.sign_in_blocked_at,
        due_on=model.due_on,
        status=DeletionStatus(model.status),
        held_scopes=tuple(_held_scope_entity(item) for item in model.held_scopes or ()),
        completed_at=model.completed_at,
        actor_id=model.actor_id,
    )


def _held_scope_entity(item: dict[str, Any]) -> HeldScope:
    return HeldScope(
        hold_id=UUID(item["hold_id"]),
        module=item["module"],
        object_type=item["object_type"],
        object_ids=tuple(UUID(object_id) for object_id in item["object_ids"]),
    )


def _held_scope_json(scope: HeldScope) -> dict[str, Any]:
    return {
        "hold_id": str(scope.hold_id),
        "module": scope.module,
        "object_type": scope.object_type,
        "object_ids": [str(object_id) for object_id in scope.object_ids],
    }


class SqlAlchemyAccountDeletionRepository(AccountDeletionRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_deletion(
        self, user_id: UUID, deletion: NewAccountDeletion
    ) -> AccountDeletion | None:
        result = await self._session.execute(
            insert(UserDeletionModel)
            .values(
                id=uuid4(),
                user_id=user_id,
                source=deletion.source.value,
                reason=deletion.reason.value,
                requested_at=deletion.requested_at,
                verified_at=deletion.verified_at or deletion.requested_at,
                sign_in_blocked_at=deletion.requested_at,
                due_on=deletion.due_on,
                status=DeletionStatus.SIGN_IN_BLOCKED.value,
                actor_id=deletion.actor_id,
            )
            .on_conflict_do_nothing(
                index_elements=[UserDeletionModel.user_id],
                index_where=UserDeletionModel.status != DeletionStatus.COMPLETED.value,
            )
            .returning(UserDeletionModel)
        )
        row = result.scalar_one_or_none()
        return _deletion_entity(row) if row is not None else None

    async def set_deletion_dates(
        self, user_id: UUID, *, requested_at: datetime, due_on: date, now: datetime
    ) -> None:
        await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(deletion_requested_at=requested_at, deletion_due_on=due_on, updated_at=now)
        )

    async def list_sign_in_blocked(
        self, *, limit: int, after: AccountDeletion | None = None
    ) -> Sequence[AccountDeletion]:
        statement = select(UserDeletionModel).where(
            UserDeletionModel.status == DeletionStatus.SIGN_IN_BLOCKED.value
        )
        if after is not None:
            statement = statement.where(
                tuple_(UserDeletionModel.due_on, UserDeletionModel.id)
                > tuple_(literal(after.due_on), literal(after.id))
            )
        result = await self._session.execute(
            statement.order_by(UserDeletionModel.due_on, UserDeletionModel.id).limit(limit)
        )
        return [_deletion_entity(row) for row in result.scalars()]

    async def lock_sign_in_blocked(self, deletion_id: UUID) -> AccountDeletion | None:
        result = await self._session.execute(
            select(UserDeletionModel)
            .where(
                UserDeletionModel.id == deletion_id,
                UserDeletionModel.status == DeletionStatus.SIGN_IN_BLOCKED.value,
            )
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        row = result.scalar_one_or_none()
        return _deletion_entity(row) if row is not None else None

    async def list_partially_held(
        self, *, limit: int, after: AccountDeletion | None = None
    ) -> Sequence[AccountDeletion]:
        statement = select(UserDeletionModel).where(
            UserDeletionModel.status == DeletionStatus.PARTIALLY_HELD.value
        )
        if after is not None:
            statement = statement.where(UserDeletionModel.id > after.id)
        result = await self._session.execute(statement.order_by(UserDeletionModel.id).limit(limit))
        return [_deletion_entity(row) for row in result.scalars()]

    async def lock_partially_held(self, deletion_id: UUID) -> AccountDeletion | None:
        result = await self._session.execute(
            select(UserDeletionModel)
            .where(
                UserDeletionModel.id == deletion_id,
                UserDeletionModel.status == DeletionStatus.PARTIALLY_HELD.value,
            )
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        row = result.scalar_one_or_none()
        return _deletion_entity(row) if row is not None else None

    async def list_active_legal_holds(self, user_id: UUID) -> Sequence[LegalHold]:
        result = await self._session.execute(
            select(UserLegalHoldModel)
            .where(
                UserLegalHoldModel.user_id == user_id,
                UserLegalHoldModel.released_at.is_(None),
            )
            .order_by(UserLegalHoldModel.placed_at, UserLegalHoldModel.id)
        )
        return [
            LegalHold(
                id=row.id,
                held_module=row.held_module,
                held_object_type=row.held_object_type,
                held_object_ids=tuple(row.held_object_ids),
            )
            for row in result.scalars()
        ]

    async def set_deleted_at(self, user_id: UUID, deleted_at: datetime) -> None:
        await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(deleted_at=deleted_at, updated_at=deleted_at)
        )

    async def clear_personal_fields(self, user_id: UUID, now: datetime) -> None:
        await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(
                display_name=None,
                date_of_birth=None,
                gender=None,
                city_id=None,
                interest_ids=[],
                spoken_languages=[],
                avatar_media_id=None,
                cover_media_id=None,
                updated_at=now,
            )
        )

    async def finish_deletion(
        self,
        deletion_id: UUID,
        *,
        status: DeletionStatus,
        held_scopes: Sequence[HeldScope],
        completed_at: datetime | None,
    ) -> None:
        await self._session.execute(
            update(UserDeletionModel)
            .where(UserDeletionModel.id == deletion_id)
            .values(
                status=status.value,
                # An empty list is stored as SQL NULL, not as JSON `null` or `[]`.
                held_scopes=[_held_scope_json(scope) for scope in held_scopes] or null(),
                completed_at=completed_at,
            )
        )
