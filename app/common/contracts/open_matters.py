"""Open matters port. Owner: reports. Consumers: users (held scopes of an erasure, the
case-linked profile view) and attendances (the case link of a correction).

Until the reports epic, users binds it to an interim adapter with no open matters.
"""

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class OpenMatter:
    case_id: UUID
    module: str  # module that holds the data, e.g. "invitations", "chats", "media"
    object_type: str  # e.g. "invitation", "message", "media"
    object_ids: tuple[UUID, ...]  # empty = every object of that type of the user


class OpenMattersReader(Protocol):
    async def get_open_matters(self, user_id: UUID) -> tuple[OpenMatter, ...]: ...

    async def is_linked_case(self, user_id: UUID, case_id: UUID) -> bool:
        """The case is open and has the user as reporter or target owner, whatever its target,
        so it may justify access to the user's data. Holds nothing."""
        ...
