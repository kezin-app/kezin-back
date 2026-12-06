from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.domain.entities import (
    DeviceLanguage,
    DeviceToken,
    StoredPushToken,
)
from app.modules.notifications.domain.enums import PushPermission, PushPlatform
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationPushTokenModel,
)

_Model = NotificationPushTokenModel


def device_language(value: str) -> DeviceLanguage:
    if value == "kk":
        return "kk"
    if value == "en":
        return "en"
    return "ru"


class SqlAlchemyPushTokenRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save_for_session(
        self,
        *,
        user_id: UUID,
        session_id: UUID,
        platform: PushPlatform,
        language: str,
        permission: PushPermission,
        token_ciphertext: bytes,
        token_hash: str,
        now: datetime,
    ) -> StoredPushToken:
        # The token moves here from any other session (of this or another user, BRQ-10 4.7).
        await self._session.execute(
            delete(_Model).where(_Model.token_hash == token_hash, _Model.session_id != session_id)
        )
        values = {
            "user_id": user_id,
            "platform": platform.value,
            "language": language,
            "permission": permission.value,
            "token_ciphertext": token_ciphertext,
            "token_hash": token_hash,
            "updated_at": now,
        }
        statement = (
            insert(_Model)
            .values(id=uuid4(), session_id=session_id, created_at=now, **values)
            .on_conflict_do_update(constraint="ux_notification_push_tokens_session", set_=values)
            .returning(
                _Model.id,
                _Model.user_id,
                _Model.session_id,
                _Model.platform,
                _Model.language,
                _Model.permission,
                _Model.created_at,
                _Model.updated_at,
            )
        )
        row = (await self._session.execute(statement)).one()
        return StoredPushToken(
            id=row.id,
            user_id=row.user_id,
            session_id=row.session_id,
            platform=PushPlatform(row.platform),
            language=device_language(row.language),
            permission=PushPermission(row.permission),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def delete_for_session(self, session_id: UUID) -> bool:
        result = await self._session.execute(
            delete(_Model).where(_Model.session_id == session_id).returning(_Model.id)
        )
        return result.first() is not None

    async def list_devices(self, user_id: UUID) -> list[DeviceToken]:
        rows = await self._session.execute(
            select(
                _Model.id,
                _Model.token_ciphertext,
                _Model.language,
                _Model.permission,
                _Model.session_id,
            )
            .where(_Model.user_id == user_id)
            .order_by(_Model.created_at, _Model.id)
        )
        return [
            DeviceToken(
                id=row.id,
                token_ciphertext=row.token_ciphertext,
                language=device_language(row.language),
                permission=PushPermission(row.permission),
                session_id=row.session_id,
            )
            for row in rows
        ]

    async def delete_by_id(self, token_id: UUID) -> None:
        await self._session.execute(delete(_Model).where(_Model.id == token_id))

    async def delete_for_user(self, user_id: UUID) -> int:
        result = await self._session.execute(
            delete(_Model).where(_Model.user_id == user_id).returning(_Model.id)
        )
        return len(result.all())
