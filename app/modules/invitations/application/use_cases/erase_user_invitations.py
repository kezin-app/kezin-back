from collections.abc import Collection, Mapping, Sequence
from typing import Any
from uuid import UUID

from app.modules.invitations.domain.interfaces.repositories import (
    InvitationRepository,
    PrivateLinkRepository,
)

MODULE = "invitations"


def held_invitation_ids(held_scopes: Sequence[Mapping[str, Any]]) -> frozenset[UUID]:
    """The ids of the held scopes that belong to this module."""
    return frozenset(
        UUID(str(object_id))
        for scope in held_scopes
        if scope.get("module") == MODULE
        for object_id in scope.get("object_ids", [])
    )


class EraseUserInvitationsUseCase:
    """`users.user.deleted` → delete the invitations the user sent or received and the user's link
    redemptions, except the ids held for module invitations (an open R11 file reports still
    reads); those go on `users.legal_hold.released`. Idempotent (BRQ-02 R7, S5; D-17)."""

    def __init__(self, invitations: InvitationRepository, links: PrivateLinkRepository) -> None:
        self._invitations = invitations
        self._links = links

    async def erase(self, user_id: UUID, held_scopes: Sequence[Mapping[str, Any]]) -> None:
        await self._invitations.delete_of_user(user_id, except_ids=held_invitation_ids(held_scopes))
        await self._links.delete_redemptions_of_user(user_id)

    async def release(self, module: str, object_ids: Collection[UUID]) -> int:
        """`users.legal_hold.released` for module invitations → erase the released rows."""
        if module != MODULE:
            return 0
        return await self._invitations.delete_by_ids(object_ids)
