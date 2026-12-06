"""In-memory doubles for the staff web-push use cases (story 20-14)."""

from collections.abc import Collection
from datetime import datetime
from uuid import UUID, uuid4

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.push import PushDeliveryReport, PushNotification
from app.modules.notifications.domain.entities import (
    DeviceLanguage,
    StaffBrowserToken,
    StoredStaffPushToken,
)
from app.modules.notifications.domain.exceptions import PushTokenKeyUnknownError


class StaffTokens:
    """One row per session, as the table: `(session_id)` and `token_hash` are unique."""

    def __init__(self) -> None:
        self.rows: dict[UUID, dict[str, object]] = {}
        self.deleted: list[UUID] = []

    def add(self, user_id: UUID, ciphertext: bytes, language: DeviceLanguage = "ru") -> UUID:
        token_id = uuid4()
        self.rows[token_id] = {
            "id": token_id,
            "user_id": user_id,
            "session_id": uuid4(),
            "ciphertext": ciphertext,
            "hash": ciphertext.decode(errors="ignore"),
            "language": language,
            "updated_at": datetime(2026, 12, 5, 9, 0),
        }
        return token_id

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
        for token_id, row in list(self.rows.items()):
            if row["hash"] == token_hash and row["session_id"] != session_id:
                del self.rows[token_id]
        existing = next((r for r in self.rows.values() if r["session_id"] == session_id), None)
        token_id = existing["id"] if existing else uuid4()
        assert isinstance(token_id, UUID)
        self.rows[token_id] = {
            "id": token_id,
            "user_id": user_id,
            "session_id": session_id,
            "ciphertext": token_ciphertext,
            "hash": token_hash,
            "language": language,
            "updated_at": now,
        }
        return StoredStaffPushToken(
            id=token_id,
            user_id=user_id,
            session_id=session_id,
            language=language,  # type: ignore[arg-type]
            created_at=now,
            updated_at=now,
        )

    async def delete_for_session(self, session_id: UUID) -> UUID | None:
        for token_id, row in list(self.rows.items()):
            if row["session_id"] == session_id:
                del self.rows[token_id]
                return token_id
        return None

    async def delete_for_user(self, user_id: UUID) -> int:
        ids = [token_id for token_id, row in self.rows.items() if row["user_id"] == user_id]
        for token_id in ids:
            del self.rows[token_id]
        return len(ids)

    async def list_for_users(self, user_ids: Collection[UUID]) -> list[StaffBrowserToken]:
        return [
            StaffBrowserToken(
                id=row["id"],  # type: ignore[arg-type]
                user_id=row["user_id"],  # type: ignore[arg-type]
                token_ciphertext=row["ciphertext"],  # type: ignore[arg-type]
                language=row["language"],  # type: ignore[arg-type]
            )
            for row in self.rows.values()
            if row["user_id"] in user_ids
        ]

    async def delete_by_id(self, token_id: UUID) -> None:
        self.deleted.append(token_id)
        self.rows.pop(token_id, None)

    async def delete_not_updated_since(self, cutoff: datetime) -> int:
        ids = [t for t, row in self.rows.items() if row["updated_at"] < cutoff]  # type: ignore[operator]
        for token_id in ids:
            del self.rows[token_id]
        return len(ids)


class StaffCipher:
    def encrypt(self, token: str) -> bytes:
        return token.encode()

    def decrypt(self, ciphertext: bytes) -> str:
        if ciphertext.startswith(b"broken"):
            raise ValueError("does not authenticate")
        if ciphertext.startswith(b"nokey"):
            raise PushTokenKeyUnknownError("unknown key")
        return ciphertext.decode()


class StaffHasher:
    def hash(self, token: str) -> str:
        return token


class WebPush:
    def __init__(self, *, rejected: Collection[str] = (), down: Collection[str] = ()) -> None:
        self.sent: list[PushNotification] = []
        self._rejected = set(rejected)
        self._down = set(down)

    async def send(self, notification: PushNotification) -> PushDeliveryReport:
        [token] = notification.device_tokens
        if token in self._down:
            raise DependencyUnavailableError("push")
        self.sent.append(notification)
        if token in self._rejected:
            return PushDeliveryReport(accepted_count=0, rejected_tokens=(token,))
        return PushDeliveryReport(accepted_count=1)
