from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.participations.domain.entities import ReliabilitySample, Restriction
from app.modules.participations.domain.enums import (
    ConfirmationStatus,
    LiftReason,
    ParticipationStatus,
    RestrictionSource,
    RestrictionStatus,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    AttendanceConfirmationModel,
    ParticipationModel,
    ReliabilityRestrictionModel,
    ReliabilitySampleModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_repositories import (
    active_restriction,
    to_restriction,
)

_LOCK_PREFIX = "participations.reliability:"


class SqlAlchemyReliabilityRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_sample_population(self, event_id: UUID, start_at: datetime) -> Sequence[UUID]:
        rows = await self._session.scalars(
            select(ParticipationModel.user_id)
            .join(
                AttendanceConfirmationModel,
                AttendanceConfirmationModel.participation_id == ParticipationModel.id,
            )
            .where(
                ParticipationModel.event_id == event_id,
                AttendanceConfirmationModel.status == ConfirmationStatus.CONFIRMED.value,
                or_(
                    ParticipationModel.status == ParticipationStatus.GOING.value,
                    and_(
                        ParticipationModel.status == ParticipationStatus.LEFT.value,
                        ParticipationModel.left_at >= start_at,
                    ),
                ),
            )
            .distinct()
        )
        return sorted(rows, key=str)

    async def upsert_samples(
        self,
        event_id: UUID,
        event_start_at: datetime,
        attended_by_user: Mapping[UUID, bool],
        *,
        counted: bool,
        now: datetime,
    ) -> None:
        if not attended_by_user:
            return
        statement = insert(ReliabilitySampleModel).values(
            [
                {
                    "user_id": user_id,
                    "event_id": event_id,
                    "event_start_at": event_start_at,
                    "attended": attended,
                    "counted": counted,
                    "updated_at": now,
                }
                for user_id, attended in attended_by_user.items()
            ]
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[ReliabilitySampleModel.user_id, ReliabilitySampleModel.event_id],
                set_={
                    "event_start_at": statement.excluded.event_start_at,
                    "attended": statement.excluded.attended,
                    "counted": statement.excluded.counted,
                    "updated_at": statement.excluded.updated_at,
                },
            )
        )

    async def lock_user(self, user_id: UUID) -> None:
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"{_LOCK_PREFIX}{user_id}"},
        )

    async def list_latest_counted_samples(
        self, user_id: UUID, limit: int
    ) -> Sequence[ReliabilitySample]:
        rows = await self._session.scalars(
            select(ReliabilitySampleModel)
            .where(ReliabilitySampleModel.user_id == user_id, ReliabilitySampleModel.counted)
            .order_by(ReliabilitySampleModel.event_start_at.desc(), ReliabilitySampleModel.event_id)
            .limit(limit)
        )
        return [
            ReliabilitySample(
                event_id=row.event_id, event_start_at=row.event_start_at, attended=row.attended
            )
            for row in rows
        ]

    async def list_active_restrictions(self, user_id: UUID, now: datetime) -> Sequence[Restriction]:
        rows = await self._session.scalars(
            select(ReliabilityRestrictionModel).where(
                ReliabilityRestrictionModel.user_id == user_id, *active_restriction(now)
            )
        )
        return [to_restriction(model) for model in rows]

    async def get_restriction(self, restriction_id: UUID) -> Restriction | None:
        model = await self._session.get(ReliabilityRestrictionModel, restriction_id)
        return None if model is None else to_restriction(model)

    async def create_restriction_if_absent(
        self,
        *,
        user_id: UUID,
        source: RestrictionSource,
        decision_id: UUID,
        reason_code: str,
        metric_percent: int | None,
        applied_at: datetime,
        ends_at: datetime | None,
        case_id: UUID | None,
    ) -> Restriction | None:
        model = (
            await self._session.execute(
                insert(ReliabilityRestrictionModel)
                .values(
                    user_id=user_id,
                    status=RestrictionStatus.ACTIVE.value,
                    source=source.value,
                    decision_id=decision_id,
                    reason_code=reason_code,
                    metric_percent=metric_percent,
                    applied_at=applied_at,
                    ends_at=ends_at,
                    case_id=case_id,
                )
                .on_conflict_do_nothing(index_elements=["decision_id"])
                .returning(ReliabilityRestrictionModel)
            )
        ).scalar_one_or_none()
        return None if model is None else to_restriction(model)

    async def lift_restriction(
        self, decision_id: UUID, *, lift_reason: LiftReason, lifted_at: datetime
    ) -> Restriction | None:
        model = (
            await self._session.execute(
                update(ReliabilityRestrictionModel)
                .where(
                    ReliabilityRestrictionModel.decision_id == decision_id,
                    ReliabilityRestrictionModel.status == RestrictionStatus.ACTIVE.value,
                )
                .values(
                    status=RestrictionStatus.LIFTED.value,
                    lift_reason=lift_reason.value,
                    lifted_at=lifted_at,
                )
                .returning(ReliabilityRestrictionModel)
            )
        ).scalar_one_or_none()
        return None if model is None else to_restriction(model)
