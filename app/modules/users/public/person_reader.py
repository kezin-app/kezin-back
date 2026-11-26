"""INTERIM (epic 2): users `PersonReader` over the template `users` and `user_profiles` tables
(auth-design.md, user decision 2026-11-25). The users epic replaces it."""

from collections.abc import Collection, Mapping, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.people import PersonRefValue
from app.modules.users.application.mappers.person_ref_mapper import person_ref_from_template
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserModel,
    UserProfileModel,
)


class InterimPersonReader:
    """INTERIM (epic 2): `PersonReader` over the template `users` and `user_profiles` tables.

    Implements `get_person_refs` only: the display name is `user_profiles.full_name`, there is
    no avatar and no account is commercial. The users epic replaces it with the reader over its
    profiles that resolves avatars through `MediaReader`.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_person_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, PersonRefValue]:
        if not user_ids:
            return {}
        rows = await self._session.execute(
            select(UserModel.id, UserModel.status, UserProfileModel.full_name)
            .outerjoin(UserProfileModel, UserProfileModel.user_id == UserModel.id)
            .where(UserModel.id.in_(set(user_ids)))
        )
        return {row.id: person_ref_from_template(row.id, row.status, row.full_name) for row in rows}

    async def search_by_display_name(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[PersonRefValue], int]:
        raise NotImplementedError(
            "PersonReader.search_by_display_name is not implemented by the interim "
            "users adapter; it arrives with users story 5"
        )
