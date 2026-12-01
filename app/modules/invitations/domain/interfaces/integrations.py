from typing import Protocol
from uuid import UUID


class PrivateLinkTokenCodec(Protocol):
    """Derives the private-link token from a link id and checks a token (invitations.md §2).

    Nothing derived from the token is stored; the token and the key are never logged.
    """

    def encode(self, link_id: UUID) -> str: ...

    def decode(self, token: str) -> UUID | None:
        """The link id, or None for any invalid shape or tag (one answer, no detail)."""
        ...
