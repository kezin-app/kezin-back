"""users `FeedPreferencesReader` over the `users` table (`_ports.md`; BRQ-02 S4.2; BRQ-03 S1.2,
S2.3).

`mode` is the stored `feed_mode` that `users_update_settings` writes; the interests and the city
are the profile's. The profile has no district, so `district_id` is always `None`.
"""

from typing import Literal, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.feed_preferences import FeedPreferences
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel

FeedModeValue = Literal["personalized", "non_personalized"]


class UsersFeedPreferencesReader:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_feed_preferences(self, user_id: UUID) -> FeedPreferences:
        """Raises `LookupError` for an unknown user: the consumer asks only for its signed-in
        viewer, so a missing row is a defect."""
        row = (
            await self._session.execute(
                select(UserModel.feed_mode, UserModel.interest_ids, UserModel.city_id).where(
                    UserModel.id == user_id
                )
            )
        ).one_or_none()
        if row is None:
            raise LookupError(f"no users row {user_id}")
        return FeedPreferences(
            mode=cast(FeedModeValue, row.feed_mode),
            interest_ids=tuple(row.interest_ids),
            city_id=row.city_id,
            district_id=None,
        )
