from collections.abc import Sequence
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    func,
    select,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.domain.entities import (
    AccountSettings,
    DataExport,
    DataExportFile,
    ExportedAccount,
    NewDataExport,
)
from app.modules.users.domain.enums import (
    CommercialSetBy,
    DataExportSource,
    DataExportStatus,
    FeedMode,
    Gender,
    InterfaceLanguage,
    Language,
    SpokenLanguage,
    UserStatus,
)
from app.modules.users.domain.interfaces.repositories import (
    DataExportRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserDataExportModel,
    UserModel,
)


def _data_export_entity(model: UserDataExportModel) -> DataExport:
    return DataExport(
        id=model.id,
        user_id=model.user_id,
        source=DataExportSource(model.source),
        status=DataExportStatus(model.status),
        requested_at=model.requested_at,
        due_on=model.due_on,
        ready_at=model.ready_at,
        link_expires_at=model.link_expires_at,
        object_key=model.object_key,
        size_bytes=model.size_bytes,
        attempts=model.attempts,
    )


def _exported_account_entity(model: UserModel) -> ExportedAccount:
    return ExportedAccount(
        user_id=model.id,
        display_name=model.display_name,
        date_of_birth=model.date_of_birth,
        gender=None if model.gender is None else Gender(model.gender),
        city_id=model.city_id,
        interest_ids=tuple(model.interest_ids),
        spoken_languages=tuple(SpokenLanguage(value) for value in model.spoken_languages),
        is_commercial=model.is_commercial,
        commercial_set_by=(
            None if model.commercial_set_by is None else CommercialSetBy(model.commercial_set_by)
        ),
        created_at=model.created_at,
        settings=AccountSettings(
            interface_language=InterfaceLanguage(model.interface_language),
            effective_language=Language(model.effective_language),
            feed_mode=FeedMode(model.feed_mode),
        ),
        is_deleted=model.status == UserStatus.DELETED.value or model.deleted_at is not None,
    )


class SqlAlchemyDataExportRepository(DataExportRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_user_exports(self, user_id: UUID) -> None:
        await self._session.execute(
            select(
                func.pg_advisory_xact_lock(func.hashtextextended(f"users.data_export:{user_id}", 0))
            )
        )

    async def get_latest(self, user_id: UUID) -> DataExport | None:
        result = await self._session.execute(
            select(UserDataExportModel)
            .where(UserDataExportModel.user_id == user_id)
            .order_by(UserDataExportModel.requested_at.desc(), UserDataExportModel.id.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _data_export_entity(model)

    async def insert(self, user_id: UUID, export: NewDataExport) -> DataExport:
        result = await self._session.execute(
            insert(UserDataExportModel)
            .values(
                id=uuid4(),
                user_id=user_id,
                source=export.source.value,
                status=DataExportStatus.PREPARING.value,
                requested_at=export.requested_at,
                due_on=export.due_on,
                attempts=0,
                actor_id=export.actor_id,
                verified_at=export.verified_at,
            )
            .returning(UserDataExportModel)
        )
        return _data_export_entity(result.scalar_one())

    async def get(self, export_id: UUID) -> DataExport | None:
        result = await self._session.execute(
            select(UserDataExportModel)
            .where(UserDataExportModel.id == export_id)
            .execution_options(populate_existing=True)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _data_export_entity(model)

    async def lock(self, export_id: UUID) -> DataExport | None:
        result = await self._session.execute(
            select(UserDataExportModel)
            .where(UserDataExportModel.id == export_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _data_export_entity(model)

    async def bump_attempts(self, export_id: UUID) -> int:
        result = await self._session.execute(
            update(UserDataExportModel)
            .where(UserDataExportModel.id == export_id)
            .values(attempts=UserDataExportModel.attempts + 1)
            .returning(UserDataExportModel.attempts)
            .execution_options(synchronize_session=False)
        )
        return int(result.scalar_one())

    async def mark_ready(self, export_id: UUID, file: DataExportFile) -> None:
        await self._session.execute(
            update(UserDataExportModel)
            .where(UserDataExportModel.id == export_id)
            .values(
                status=DataExportStatus.READY.value,
                ready_at=file.ready_at,
                link_expires_at=file.link_expires_at,
                object_key=file.object_key,
                size_bytes=file.size_bytes,
            )
            .execution_options(synchronize_session=False)
        )

    async def lock_link_expired(
        self, now: datetime, *, limit: int, after: DataExport | None = None
    ) -> Sequence[DataExport]:
        statement = select(UserDataExportModel).where(
            UserDataExportModel.status == DataExportStatus.READY.value,
            UserDataExportModel.link_expires_at <= now,
        )
        if after is not None and after.link_expires_at is not None:
            statement = statement.where(
                tuple_(UserDataExportModel.link_expires_at, UserDataExportModel.id)
                > tuple_(after.link_expires_at, after.id)
            )
        result = await self._session.execute(
            statement.order_by(UserDataExportModel.link_expires_at, UserDataExportModel.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        return [_data_export_entity(model) for model in result.scalars()]

    async def lock_open_for_user(self, user_id: UUID) -> Sequence[DataExport]:
        result = await self._session.execute(
            select(UserDataExportModel)
            .where(
                UserDataExportModel.user_id == user_id,
                UserDataExportModel.status.in_(
                    (DataExportStatus.PREPARING.value, DataExportStatus.READY.value)
                ),
            )
            .order_by(UserDataExportModel.requested_at, UserDataExportModel.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return [_data_export_entity(model) for model in result.scalars()]

    async def mark_expired(self, export_id: UUID) -> None:
        await self._session.execute(
            update(UserDataExportModel)
            .where(UserDataExportModel.id == export_id)
            .values(status=DataExportStatus.EXPIRED.value, object_key=None)
            .execution_options(synchronize_session=False)
        )

    async def get_exported_account(self, user_id: UUID) -> ExportedAccount | None:
        result = await self._session.execute(
            select(UserModel)
            .where(UserModel.id == user_id)
            .execution_options(populate_existing=True)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _exported_account_entity(model)
