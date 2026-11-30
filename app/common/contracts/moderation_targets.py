"""Moderation target port. Owner: reports (contract); implemented by events (`event`, `photo`),
users (`user`, `avatar`, `cover_photo`), chats (`message`) and invitations (`invitation`).

`app/core/dependencies.py` binds the readers as a `Mapping[str, ModerationTargetReader]` keyed
by target type. Until an owner epic lands, its types are served by an `INTERIM (epic 10)`
adapter in the reports module that finds no target.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID


@dataclass(frozen=True)
class ModerationTargetSnapshot:
    target_type: str  # ReportTargetType value
    target_id: UUID  # media id for avatar / cover_photo / photo
    owner_user_id: UUID | None
    title: str
    payload: Mapping[str, Any]  # JSON-serializable snapshot
    media_ids: tuple[UUID, ...]
    is_removed: bool


class ModerationTargetReader(Protocol):
    supported_types: frozenset[str]

    async def snapshot(
        self, target_type: str, target_id: UUID, viewer_id: UUID | None
    ) -> ModerationTargetSnapshot | None: ...

    # None when the target does not exist or the viewer may not see it
    # (viewer_id None = guest: Published Public Events only)
