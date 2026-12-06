from collections.abc import Collection
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.domain.entities import StaffBrowserToken, StoredStaffPushToken
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationStaffPushTokenModel,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_push_token_repository import (
    device_language,
)

_Model = NotificationStaffPushTokenModel


class SqlAlchemyStaffPushTokenRepository:
    """`notification_staff_push_tokens` (story 20-14; Decision D-35). Never commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save_for_session(
        self,
        *,
        user_id: UUID,
        session_id: UUID,
        language: str,
        token_ciphertext: bytes,
        token_hash: str,
        now: datetime,
    ) -> StoredStaffPushToken:
        # One browser profile, one owner: the token moves here from any other session.
        await self._session.execute(
            delete(_Model).where(_Model.token_hash == token_hash, _Model.session_id != session_id)
        )
        values = {
            "user_id": user_id,
            "language": language,
            "token_ciphertext": token_ciphertext,
            "token_hash": token_hash,
            "updated_at": now,
        }
        statement = (
            insert(_Model)
            .values(id=uuid4(), session_id=session_id, created_at=now, **values)
            .on_conflict_do_update(
                constraint="ux_notification_staff_push_tokens_session", set_=values
            )
            .returning(
                _Model.id,
                _Model.user_id,
                _Model.session_id,
                _Model.language,
                _Model.created_at,
                _Model.updated_at,
            )
        )
        row = (await self._session.execute(statement)).one()
        return StoredStaffPushToken(
            id=row.id,
            user_id=row.user_id,
            session_id=row.session_id,
            language=device_language(row.language),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def delete_for_session(self, session_id: UUID) -> UUID | None:
        result = await self._session.execute(
            delete(_Model).where(_Model.session_id == session_id).returning(_Model.id)
        )
        return result.scalar_one_or_none()

    async def delete_for_user(self, user_id: UUID) -> int:
        result = await self._session.execute(
            delete(_Model).where(_Model.user_id == user_id).returning(_Model.id)
        )
        return len(result.all())

    async def list_for_users(self, user_ids: Collection[UUID]) -> list[StaffBrowserToken]:
        if not user_ids:
            return []
        rows = await self._session.execute(
            select(_Model.id, _Model.user_id, _Model.token_ciphertext, _Model.language)
            .where(_Model.user_id.in_(list(user_ids)))
            .order_by(_Model.created_at, _Model.id)
        )
        return [
            StaffBrowserToken(
                id=row.id,
                user_id=row.user_id,
                token_ciphertext=row.token_ciphertext,
                language=device_language(row.language),
            )
            for row in rows
        ]

    async def delete_by_id(self, token_id: UUID) -> None:
        await self._session.execute(delete(_Model).where(_Model.id == token_id))

    async def delete_not_updated_since(self, cutoff: datetime) -> int:
        result = await self._session.execute(
            delete(_Model).where(_Model.updated_at < cutoff).returning(_Model.id)
        )
        return len(result.all())
