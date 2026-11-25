"""Person reference port. Owner: users. Consumers: events, participations, attendances,
invitations, chats, blocks, reports, audits, incidents, auth (account A preview, BRQ-01 A12).

Until the users epic, users implements it with an interim adapter.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.common.contracts.media import MediaImageValue


@dataclass(frozen=True)
class PersonRefValue:
    user_id: UUID
    display_name: str  # raw; the API boundary renders the localized "Deleted user" when is_deleted
    avatar: MediaImageValue | None  # resolved by users through MediaReader; hidden avatar -> None
    is_deleted: bool  # status deletion_requested or deleted
    is_commercial: bool


class PersonReader(Protocol):
    async def get_person_refs(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, PersonRefValue]: ...

    async def search_by_display_name(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[PersonRefValue], int]: ...  # active app users only, display name only
