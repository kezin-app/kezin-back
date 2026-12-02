from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.domain.entities import (
    AccountSettings,
    AppAccount,
    AppProfile,
    CommercialChange,
    ProfileChange,
    SettingsChange,
)
from app.modules.users.domain.enums import (
    CommercialSetBy,
    FeedMode,
    Gender,
    InterfaceLanguage,
    Language,
    ProfilePhoto,
    SpokenLanguage,
    UserRole,
    UserStatus,
)
from app.modules.users.domain.interfaces.repositories import (
    AccountRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserModel,
)


def _app_account_entity(model: UserModel) -> AppAccount:
    return AppAccount(
        user_id=model.id,
        status=UserStatus(model.status),
        display_name=model.display_name,
        settings=AccountSettings(
            interface_language=InterfaceLanguage(model.interface_language),
            effective_language=Language(model.effective_language),
            feed_mode=FeedMode(model.feed_mode),
        ),
        is_commercial=model.is_commercial,
        created_at=model.created_at,
        avatar_media_id=model.avatar_media_id,
    )


def _app_profile_entity(model: UserModel) -> AppProfile:
    return AppProfile(
        user_id=model.id,
        role=UserRole(model.role),
        status=UserStatus(model.status),
        display_name=model.display_name,
        gender=None if model.gender is None else Gender(model.gender),
        city_id=model.city_id,
        interest_ids=tuple(model.interest_ids),
        spoken_languages=tuple(SpokenLanguage(value) for value in model.spoken_languages),
        avatar_media_id=model.avatar_media_id,
        cover_media_id=model.cover_media_id,
        is_commercial=model.is_commercial,
        commercial_set_by=(
            None if model.commercial_set_by is None else CommercialSetBy(model.commercial_set_by)
        ),
        created_at=model.created_at,
        commercial_set_at=model.commercial_set_at,
    )


def _profile_values(change: ProfileChange) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if change.display_name is not None:
        values["display_name"] = change.display_name
    if change.interest_ids is not None:
        values["interest_ids"] = list(change.interest_ids)
    if change.spoken_languages is not None:
        values["spoken_languages"] = [language.value for language in change.spoken_languages]
    if change.city_id is not None:
        values["city_id"] = change.city_id
    if change.is_gender_set:
        values["gender"] = None if change.gender is None else change.gender.value
    return values


class SqlAlchemyAccountRepository(AccountRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_account(self, user_id: UUID) -> AppAccount | None:
        model = await self._session.get(UserModel, user_id)
        return None if model is None else _app_account_entity(model)

    async def update_settings(self, user_id: UUID, change: SettingsChange, now: datetime) -> None:
        values: dict[str, Any] = {
            column: value.value
            for column, value in (
                ("interface_language", change.interface_language),
                ("effective_language", change.effective_language),
                ("feed_mode", change.feed_mode),
            )
            if value is not None
        }
        if not values:
            return
        await self._session.execute(
            update(UserModel).where(UserModel.id == user_id).values(**values, updated_at=now)
        )

    async def get_profile(self, user_id: UUID) -> AppProfile | None:
        result = await self._session.execute(select(UserModel).where(UserModel.id == user_id))
        model = result.scalar_one_or_none()
        return None if model is None else _app_profile_entity(model)

    async def lock_profile(self, user_id: UUID) -> AppProfile | None:
        result = await self._session.execute(
            select(UserModel)
            .where(UserModel.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _app_profile_entity(model)

    async def update_profile(self, user_id: UUID, change: ProfileChange, now: datetime) -> None:
        values = _profile_values(change)
        if not values:
            return
        await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(**values, updated_at=now)
            .execution_options(synchronize_session=False)
        )

    async def set_photo(
        self, user_id: UUID, photo: ProfilePhoto, media_id: UUID | None, now: datetime
    ) -> None:
        column = "avatar_media_id" if photo is ProfilePhoto.AVATAR else "cover_media_id"
        await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values({column: media_id, "updated_at": now})
            .execution_options(synchronize_session=False)
        )

    async def update_commercial(
        self, user_id: UUID, change: CommercialChange, now: datetime
    ) -> None:
        await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(
                is_commercial=change.is_commercial,
                commercial_set_by=change.set_by.value,
                commercial_set_at=change.set_at,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )

    async def clear_commercial(self, user_id: UUID, now: datetime) -> None:
        await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(
                is_commercial=False,
                commercial_set_by=None,
                commercial_set_at=None,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
