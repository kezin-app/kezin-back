"""INTERIM (epic 14): stands in for invitations `EventJoinRightReader` until the invitations epic.

No invitation or private link exists yet, so nobody holds a join right.
"""

from uuid import UUID

from app.common.contracts.event_join_rights import JoinRight


class NoJoinRightReader:
    """INTERIM (epic 14): stands in for invitations `EventJoinRightReader` until the invitations
    epic."""

    async def get_join_right(self, event_id: UUID, user_id: UUID) -> JoinRight:
        return JoinRight(granted=False, via=None)
