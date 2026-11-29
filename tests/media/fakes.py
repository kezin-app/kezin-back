from collections.abc import Collection, Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.enums import (
    ImagePurpose,
    MediaStatus,
    MediaVisibility,
)

CDN = "https://cdn.example.test/bucket"
T0 = datetime(2026, 11, 29, 8, 0, tzinfo=UTC)


def record(**overrides: object) -> MediaRecord:
    fields: dict[str, object] = {
        "id": uuid4(),
        "owner_user_id": uuid4(),
        "purpose": ImagePurpose.AVATAR,
        "status": MediaStatus.READY,
        "rejection_reason": None,
        "visibility": MediaVisibility.VISIBLE,
        "alt_text": "A face",
        "object_key": "public/avatar/token.jpg",
        "width": 400,
        "height": 300,
        "created_at": T0,
        "file_deleted_at": None,
    }
    fields.update(overrides)
    return MediaRecord(**fields)  # type: ignore[arg-type]


class RepositoryFake:
    def __init__(self, *records: MediaRecord, failing: Exception | None = None) -> None:
        self.records = {item.id: item for item in records}
        self.failing = failing

    async def get_owned(self, media_id: UUID, owner_id: UUID) -> MediaRecord | None:
        item = self.records.get(media_id)
        return item if item is not None and item.owner_user_id == owner_id else None

    async def list_by_ids(self, media_ids: Collection[UUID]) -> Sequence[MediaRecord]:
        if self.failing is not None:
            raise self.failing
        return [self.records[i] for i in media_ids if i in self.records]


class SignerFake:
    def __init__(self) -> None:
        self.signed: list[tuple[str, int]] = []

    async def sign_get(self, object_key: str, *, ttl_seconds: int) -> str:
        self.signed.append((object_key, ttl_seconds))
        return f"https://signed.example.test/{object_key}?ttl={ttl_seconds}"
