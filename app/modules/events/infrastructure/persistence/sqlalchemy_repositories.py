from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.events.domain.entities import EventMembershipFacts
from app.modules.events.domain.enums import EventState, JoinPolicy
from app.modules.events.infrastructure.persistence.sqlalchemy_models import EventModel


class SqlAlchemyEventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_membership_facts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventMembershipFacts]:
        if not event_ids:
            return {}
        rows = await self._session.execute(
            select(
                EventModel.id,
                EventModel.organizer_id,
                EventModel.state,
                EventModel.start_at,
                EventModel.capacity,
                EventModel.join_policy,
            ).where(EventModel.id.in_(set(event_ids)), EventModel.deleted_at.is_(None))
        )
        return {
            row.id: EventMembershipFacts(
                event_id=row.id,
                organizer_id=row.organizer_id,
                state=EventState(row.state),
                start_at=row.start_at,
                capacity=row.capacity,
                join_policy=JoinPolicy(row.join_policy),
            )
            for row in rows
        }
