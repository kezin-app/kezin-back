"""`ModerationRestrictionReader`: events refuses a public event of an organizer under a
`no_public_event_creation` restriction (reports.md §5.1; BRQ-04 R1, A24). Reads only."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.common.clock import Clock, utc_now
from app.common.contracts.moderation_restrictions import ActiveRestriction
from app.modules.reports.domain.enums import ActionType, RestrictionKind
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ModerationActionModel,
)

KIND = RestrictionKind.NO_PUBLIC_EVENT_CREATION.value


class ReportsModerationRestrictionReader:
    def __init__(self, session: AsyncSession, clock: Clock = utc_now) -> None:
        self._session = session
        self._clock = clock

    async def get_active_restriction(self, user_id: UUID, kind: str) -> ActiveRestriction | None:
        """The running `restrict` action of this kind: started, not ended, not reverted, not
        rejected. Only `no_public_event_creation` is read through this port (AD-17)."""
        if kind != KIND:
            return None
        now: datetime = self._clock()
        restore = aliased(ModerationActionModel)
        row = (
            await self._session.execute(
                select(ModerationActionModel)
                .where(
                    ModerationActionModel.subject_user_id == user_id,
                    ModerationActionModel.action_type == ActionType.RESTRICT.value,
                    ModerationActionModel.restriction_kind == KIND,
                    ModerationActionModel.case_id.is_not(None),
                    ModerationActionModel.rejected_at.is_(None),
                    ModerationActionModel.starts_at <= now,
                    (ModerationActionModel.ends_at.is_(None))
                    | (ModerationActionModel.ends_at > now),
                    ~exists().where(
                        restore.action_type == ActionType.RESTORE.value,
                        restore.reverts_action_id == ModerationActionModel.id,
                    ),
                )
                .order_by(ModerationActionModel.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if row is None or row.case_id is None:
            return None
        return ActiveRestriction(
            kind="no_public_event_creation",
            action_id=row.id,
            case_id=row.case_id,
            ends_at=row.ends_at,
        )
