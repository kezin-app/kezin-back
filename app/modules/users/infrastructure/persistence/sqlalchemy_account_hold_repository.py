from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.domain.entities import (
    AccountHold,
    DerivedAccountStatus,
    HoldRelease,
    LockedAccount,
    NewAccountHold,
)
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    HoldReleaseCause,
    UserRole,
    UserStatus,
)
from app.modules.users.domain.interfaces.repositories import (
    AccountHoldRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAccountHoldModel,
    UserModel,
)

_RELEASABLE_KINDS = (AccountHoldKind.SUSPENSION.value, AccountHoldKind.BAN.value)


def _hold_entity(model: UserAccountHoldModel) -> AccountHold:
    return AccountHold(
        hold_id=model.hold_id,
        user_id=model.user_id,
        kind=AccountHoldKind(model.kind),
        source=AccountHoldSource(model.source),
        source_ref=model.source_ref,
        reason_code=model.reason_code,
        case_id=model.case_id,
        starts_at=model.starts_at,
        ends_at=model.ends_at,
        created_at=model.created_at,
        released_at=model.released_at,
        release_cause=(
            HoldReleaseCause(model.release_cause) if model.release_cause is not None else None
        ),
    )


def _locked_account(model: UserModel) -> LockedAccount:
    return LockedAccount(
        user_id=model.id,
        role=UserRole(model.role),
        derived=DerivedAccountStatus(
            status=UserStatus(model.status),
            status_until=model.status_until,
            status_reason_code=model.status_reason_code,
            status_case_id=model.status_case_id,
        ),
        authorization_version=model.authorization_version,
        deleted_at=model.deleted_at,
    )


class SqlAlchemyAccountHoldRepository(AccountHoldRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_accounts(self, user_ids: Collection[UUID]) -> Mapping[UUID, LockedAccount]:
        if not user_ids:
            return {}
        result = await self._session.execute(
            select(UserModel)
            .where(UserModel.id.in_(set(user_ids)))
            .order_by(UserModel.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return {row.id: _locked_account(row) for row in result.scalars()}

    async def insert_hold(
        self, user_id: UUID, hold: NewAccountHold, now: datetime
    ) -> AccountHold | None:
        result = await self._session.execute(
            insert(UserAccountHoldModel)
            .values(
                hold_id=uuid4(),
                user_id=user_id,
                kind=hold.kind.value,
                source=hold.source.value,
                source_ref=hold.source_ref,
                reason_code=hold.reason_code,
                case_id=hold.case_id,
                starts_at=hold.starts_at,
                ends_at=hold.ends_at,
                created_at=now,
            )
            .on_conflict_do_nothing()
            .returning(UserAccountHoldModel)
        )
        row = result.scalar_one_or_none()
        return _hold_entity(row) if row is not None else None

    async def release_hold(
        self, user_id: UUID, release: HoldRelease, now: datetime
    ) -> AccountHold | None:
        result = await self._session.execute(
            update(UserAccountHoldModel)
            .where(
                UserAccountHoldModel.user_id == user_id,
                UserAccountHoldModel.source_ref == release.source_ref,
                UserAccountHoldModel.kind.in_(_RELEASABLE_KINDS),
                UserAccountHoldModel.released_at.is_(None),
            )
            .values(released_at=now, release_cause=release.release_cause.value)
            .returning(UserAccountHoldModel)
        )
        row = result.scalars().first()
        return _hold_entity(row) if row is not None else None

    async def list_active_holds(self, user_id: UUID, now: datetime) -> Sequence[AccountHold]:
        result = await self._session.execute(
            select(UserAccountHoldModel)
            .where(
                UserAccountHoldModel.user_id == user_id,
                UserAccountHoldModel.released_at.is_(None),
                or_(UserAccountHoldModel.ends_at.is_(None), UserAccountHoldModel.ends_at > now),
            )
            .order_by(UserAccountHoldModel.created_at, UserAccountHoldModel.hold_id)
        )
        return [_hold_entity(row) for row in result.scalars()]

    async def write_derived_status(
        self, user_id: UUID, derived: DerivedAccountStatus, now: datetime
    ) -> int:
        result = await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(
                status=derived.status.value,
                status_until=derived.status_until,
                status_reason_code=derived.status_reason_code,
                status_case_id=derived.status_case_id,
                authorization_version=UserModel.authorization_version + 1,
                updated_at=now,
            )
            .returning(UserModel.authorization_version)
        )
        return int(result.scalar_one())
