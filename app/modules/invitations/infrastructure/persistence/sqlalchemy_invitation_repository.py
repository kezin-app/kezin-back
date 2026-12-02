from collections.abc import Collection
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import InvitationModel


class SqlAlchemyInvitationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_invited_recipient_ids(
        self, *, event_id: UUID, sender_id: UUID, recipient_ids: Collection[UUID]
    ) -> frozenset[UUID]:
        if not recipient_ids:
            return frozenset()
        rows = await self._session.execute(
            select(InvitationModel.recipient_id).where(
                InvitationModel.event_id == event_id,
                InvitationModel.sender_id == sender_id,
                InvitationModel.recipient_id.in_(recipient_ids),
            )
        )
        return frozenset(rows.scalars())
