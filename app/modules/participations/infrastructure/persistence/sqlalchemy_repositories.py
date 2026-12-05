from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, Select, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.participations.domain.entities import (
    Confirmation,
    EventCounter,
    Participation,
    Restriction,
    WaitingEntry,
)
from app.modules.participations.domain.enums import (
    ConfirmationSource,
    ConfirmationStatus,
    Decision,
    EndReason,
    ExpiryReason,
    JoinPath,
    OverrideAction,
    ParticipationStatus,
    RestrictionSource,
    RestrictionStatus,
    WaitlistStatus,
)
from app.modules.participations.domain.interfaces.repositories import (
    EventTallies,
    GoingParticipant,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    AttendanceConfirmationModel,
    ParticipationEventCounterModel,
    ParticipationModel,
    ReliabilityRestrictionModel,
    RestrictionOverrideLogModel,
    WaitlistEntryModel,
)

_GOING = ParticipationStatus.GOING.value
_PENDING = ParticipationStatus.PENDING.value
_WAITING = WaitlistStatus.WAITING.value
_CONFIRMED = ConfirmationStatus.CONFIRMED.value


def to_counter(model: ParticipationEventCounterModel) -> EventCounter:
    return EventCounter(
        event_id=model.event_id,
        organizer_id=model.organizer_id,
        capacity=model.capacity,
        going_count=model.going_count,
        start_at=model.start_at,
        end_at=model.end_at,
        last_material_change_at=model.last_material_change_at,
        joinable=model.joinable,
        going_count_at_start=model.going_count_at_start,
        start_processed_at=model.start_processed_at,
        cancelled_at=model.cancelled_at,
    )


def to_participation(model: ParticipationModel) -> Participation:
    return Participation(
        id=model.id,
        event_id=model.event_id,
        user_id=model.user_id,
        status=ParticipationStatus(model.status),
        join_path=JoinPath(model.join_path),
        via_reliability_restriction=model.via_reliability_restriction,
        requested_at=model.requested_at,
        decision=Decision(model.decision) if model.decision else None,
        decided_by=model.decided_by,
        decided_at=model.decided_at,
        expiry_reason=ExpiryReason(model.expiry_reason) if model.expiry_reason else None,
        joined_at=model.joined_at,
        left_at=model.left_at,
        end_reason=EndReason(model.end_reason) if model.end_reason else None,
        late_withdrawal=model.late_withdrawal,
        created_at=model.created_at,
    )


def to_confirmation(model: AttendanceConfirmationModel) -> Confirmation:
    return Confirmation(
        participation_id=model.participation_id,
        status=ConfirmationStatus(model.status),
        source=ConfirmationSource(model.source),
        confirmed_at=model.confirmed_at,
        reset_at=model.reset_at,
    )


def to_restriction(model: ReliabilityRestrictionModel) -> Restriction:
    return Restriction(
        id=model.id,
        user_id=model.user_id,
        source=RestrictionSource(model.source),
        decision_id=model.decision_id,
        reason_code=model.reason_code,
        metric_percent=model.metric_percent,
        applied_at=model.applied_at,
        ends_at=model.ends_at,
        active=model.status == RestrictionStatus.ACTIVE.value,
    )


def waiting_queue() -> Select[tuple[WaitlistEntryModel, int]]:
    """Waiting entries with their position: priority first, then request time (4.7)."""
    position = (
        func.row_number()
        .over(
            partition_by=WaitlistEntryModel.event_id,
            order_by=(
                WaitlistEntryModel.is_priority.desc(),
                WaitlistEntryModel.created_at,
                WaitlistEntryModel.id,
            ),
        )
        .label("position")
    )
    return select(WaitlistEntryModel, position).where(WaitlistEntryModel.status == _WAITING)


def to_waiting_entry(model: WaitlistEntryModel, position: int) -> WaitingEntry:
    return WaitingEntry(
        id=model.id,
        event_id=model.event_id,
        user_id=model.user_id,
        participation_id=model.participation_id,
        is_priority=model.is_priority,
        created_at=model.created_at,
        position=position,
    )


def _queue_row_to_entry(row: Any) -> WaitingEntry:
    return WaitingEntry(
        id=row.id,
        event_id=row.event_id,
        user_id=row.user_id,
        participation_id=row.participation_id,
        is_priority=row.is_priority,
        created_at=row.created_at,
        position=row.position,
    )


def _open_requests(event_id: UUID) -> list[ColumnElement[bool]]:
    """Pending and undecided: an approved-while-full request waits in the Waitlist instead."""
    return [
        ParticipationModel.event_id == event_id,
        ParticipationModel.status == _PENDING,
        ParticipationModel.decision.is_(None),
    ]


def _active_restriction(now: datetime) -> list[ColumnElement[bool]]:
    return [
        ReliabilityRestrictionModel.status == RestrictionStatus.ACTIVE.value,
        or_(
            ReliabilityRestrictionModel.ends_at.is_(None), ReliabilityRestrictionModel.ends_at > now
        ),
    ]


class SqlAlchemyParticipationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_counter(self, event_id: UUID) -> EventCounter | None:
        model = await self._session.get(ParticipationEventCounterModel, event_id)
        return None if model is None else to_counter(model)

    async def get_counters(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventCounter]:
        if not event_ids:
            return {}
        rows = await self._session.scalars(
            select(ParticipationEventCounterModel).where(
                ParticipationEventCounterModel.event_id.in_(event_ids)
            )
        )
        return {model.event_id: to_counter(model) for model in rows}

    async def get_tallies(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventTallies]:
        if not event_ids:
            return {}
        confirmed = dict(
            (
                await self._session.execute(
                    select(ParticipationModel.event_id, func.count())
                    .join(
                        AttendanceConfirmationModel,
                        AttendanceConfirmationModel.participation_id == ParticipationModel.id,
                    )
                    .where(
                        ParticipationModel.event_id.in_(event_ids),
                        ParticipationModel.status == _GOING,
                        AttendanceConfirmationModel.status == _CONFIRMED,
                    )
                    .group_by(ParticipationModel.event_id)
                )
            )
            .tuples()
            .all()
        )
        pending = dict(
            (
                await self._session.execute(
                    select(ParticipationModel.event_id, func.count())
                    .where(
                        ParticipationModel.event_id.in_(event_ids),
                        ParticipationModel.status == _PENDING,
                    )
                    .group_by(ParticipationModel.event_id)
                )
            )
            .tuples()
            .all()
        )
        waiting = dict(
            (
                await self._session.execute(
                    select(WaitlistEntryModel.event_id, func.count())
                    .where(
                        WaitlistEntryModel.event_id.in_(event_ids),
                        WaitlistEntryModel.status == _WAITING,
                    )
                    .group_by(WaitlistEntryModel.event_id)
                )
            )
            .tuples()
            .all()
        )
        return {
            event_id: EventTallies(
                confirmed_count=confirmed.get(event_id, 0),
                pending_count=pending.get(event_id, 0),
                waitlist_count=waiting.get(event_id, 0),
            )
            for event_id in event_ids
        }

    async def get_latest_participation(self, event_id: UUID, user_id: UUID) -> Participation | None:
        model = await self._session.scalar(
            select(ParticipationModel)
            .where(ParticipationModel.event_id == event_id, ParticipationModel.user_id == user_id)
            .order_by(ParticipationModel.created_at.desc(), ParticipationModel.id.desc())
            .limit(1)
        )
        return None if model is None else to_participation(model)

    async def list_active_participations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, Participation]:
        if not event_ids:
            return {}
        rows = await self._session.scalars(
            select(ParticipationModel).where(
                ParticipationModel.user_id == user_id,
                ParticipationModel.event_id.in_(event_ids),
                ParticipationModel.status.in_((_GOING, _PENDING)),
            )
        )
        return {model.event_id: to_participation(model) for model in rows}

    async def list_waiting_entries_of_user(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, WaitingEntry]:
        if not event_ids:
            return {}
        queue = waiting_queue().where(WaitlistEntryModel.event_id.in_(event_ids)).subquery()
        entry = queue.c
        rows = await self._session.execute(select(queue).where(entry.user_id == user_id))
        return {
            row.event_id: WaitingEntry(
                id=row.id,
                event_id=row.event_id,
                user_id=row.user_id,
                participation_id=row.participation_id,
                is_priority=row.is_priority,
                created_at=row.created_at,
                position=row.position,
            )
            for row in rows
        }

    async def get_confirmations(
        self, participation_ids: Sequence[UUID]
    ) -> Mapping[UUID, Confirmation]:
        if not participation_ids:
            return {}
        rows = await self._session.scalars(
            select(AttendanceConfirmationModel).where(
                AttendanceConfirmationModel.participation_id.in_(participation_ids)
            )
        )
        return {model.participation_id: to_confirmation(model) for model in rows}

    async def list_going(self, event_id: UUID) -> Sequence[GoingParticipant]:
        rows = await self._session.execute(
            select(ParticipationModel, AttendanceConfirmationModel)
            .outerjoin(
                AttendanceConfirmationModel,
                AttendanceConfirmationModel.participation_id == ParticipationModel.id,
            )
            .where(ParticipationModel.event_id == event_id, ParticipationModel.status == _GOING)
            .order_by(ParticipationModel.joined_at, ParticipationModel.id)
        )
        return [
            GoingParticipant(
                participation_id=participation.id,
                user_id=participation.user_id,
                joined_at=participation.joined_at or participation.created_at,
                confirmation=None if confirmation is None else to_confirmation(confirmation),
            )
            for participation, confirmation in rows.tuples()
        ]

    async def list_waiting_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        rows = await self._session.scalars(
            select(WaitlistEntryModel.user_id)
            .where(WaitlistEntryModel.event_id == event_id, WaitlistEntryModel.status == _WAITING)
            .order_by(
                WaitlistEntryModel.is_priority.desc(),
                WaitlistEntryModel.created_at,
                WaitlistEntryModel.id,
            )
        )
        return list(rows)

    async def list_pending_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        rows = await self._session.scalars(
            select(ParticipationModel.user_id)
            .where(ParticipationModel.event_id == event_id, ParticipationModel.status == _PENDING)
            .order_by(ParticipationModel.requested_at, ParticipationModel.id)
        )
        return list(rows)

    async def list_open_requests(
        self, event_id: UUID, *, ascending: bool, offset: int, limit: int
    ) -> Sequence[Participation]:
        order = (
            (ParticipationModel.requested_at.asc(), ParticipationModel.id.asc())
            if ascending
            else (ParticipationModel.requested_at.desc(), ParticipationModel.id.desc())
        )
        rows = await self._session.scalars(
            select(ParticipationModel)
            .where(*_open_requests(event_id))
            .order_by(*order)
            .offset(offset)
            .limit(limit)
        )
        return [to_participation(model) for model in rows]

    async def count_open_requests(self, event_id: UUID) -> int:
        total = await self._session.scalar(
            select(func.count()).select_from(ParticipationModel).where(*_open_requests(event_id))
        )
        return total or 0

    async def list_waitlist(
        self, event_id: UUID, *, ascending: bool, offset: int, limit: int
    ) -> Sequence[WaitingEntry]:
        queue = waiting_queue().where(WaitlistEntryModel.event_id == event_id).subquery()
        position = queue.c.position.asc() if ascending else queue.c.position.desc()
        rows = await self._session.execute(
            select(queue).order_by(position).offset(offset).limit(limit)
        )
        return [_queue_row_to_entry(row) for row in rows]

    async def count_waitlist(self, event_id: UUID) -> int:
        total = await self._session.scalar(
            select(func.count()).where(
                WaitlistEntryModel.event_id == event_id, WaitlistEntryModel.status == _WAITING
            )
        )
        return total or 0

    async def get_waiting_entry(self, event_id: UUID, entry_id: UUID) -> WaitingEntry | None:
        queue = waiting_queue().where(WaitlistEntryModel.event_id == event_id).subquery()
        row = (await self._session.execute(select(queue).where(queue.c.id == entry_id))).first()
        return None if row is None else _queue_row_to_entry(row)

    async def list_counters_of_user_relations(
        self, user_id: UUID, now: datetime, *, organizer_id: UUID | None = None
    ) -> Sequence[EventCounter]:
        counter = ParticipationEventCounterModel
        related = (
            select(ParticipationModel.event_id)
            .where(
                ParticipationModel.user_id == user_id,
                ParticipationModel.status.in_((_GOING, _PENDING)),
            )
            .union(
                select(WaitlistEntryModel.event_id).where(
                    WaitlistEntryModel.user_id == user_id, WaitlistEntryModel.status == _WAITING
                )
            )
        )
        statement = select(counter).where(
            counter.event_id.in_(related),
            counter.cancelled_at.is_(None),
            counter.end_at > now,
        )
        if organizer_id is not None:
            statement = statement.where(counter.organizer_id == organizer_id)
        rows = await self._session.scalars(statement.order_by(counter.event_id))
        return [to_counter(model) for model in rows]

    async def count_user_active(self, user_id: UUID) -> tuple[int, int, int]:
        by_status = dict(
            (
                await self._session.execute(
                    select(ParticipationModel.status, func.count())
                    .where(
                        ParticipationModel.user_id == user_id,
                        ParticipationModel.status.in_((_GOING, _PENDING)),
                    )
                    .group_by(ParticipationModel.status)
                )
            )
            .tuples()
            .all()
        )
        waiting = await self._session.scalar(
            select(func.count()).where(
                WaitlistEntryModel.user_id == user_id, WaitlistEntryModel.status == _WAITING
            )
        )
        return by_status.get(_GOING, 0), waiting or 0, by_status.get(_PENDING, 0)

    async def list_active_restrictions(self, user_id: UUID, now: datetime) -> Sequence[Restriction]:
        rows = await self._session.scalars(
            select(ReliabilityRestrictionModel).where(
                ReliabilityRestrictionModel.user_id == user_id, *_active_restriction(now)
            )
        )
        return [to_restriction(model) for model in rows]

    async def list_restricted_user_ids(
        self, user_ids: Sequence[UUID], now: datetime
    ) -> frozenset[UUID]:
        if not user_ids:
            return frozenset()
        rows = await self._session.scalars(
            select(ReliabilityRestrictionModel.user_id)
            .where(ReliabilityRestrictionModel.user_id.in_(user_ids), *_active_restriction(now))
            .distinct()
        )
        return frozenset(rows)

    async def lock_counter(self, event_id: UUID) -> EventCounter | None:
        model = await self._session.scalar(
            select(ParticipationEventCounterModel)
            .where(ParticipationEventCounterModel.event_id == event_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return None if model is None else to_counter(model)

    async def lock_latest_participation(
        self, event_id: UUID, user_id: UUID
    ) -> Participation | None:
        model = await self._session.scalar(
            select(ParticipationModel)
            .where(ParticipationModel.event_id == event_id, ParticipationModel.user_id == user_id)
            .order_by(ParticipationModel.created_at.desc(), ParticipationModel.id.desc())
            .limit(1)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return None if model is None else to_participation(model)

    async def lock_participation(self, participation_id: UUID) -> Participation | None:
        model = await self._session.scalar(
            select(ParticipationModel)
            .where(ParticipationModel.id == participation_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return None if model is None else to_participation(model)

    async def decide_request(
        self,
        participation_id: UUID,
        *,
        decision: Decision,
        decided_by: UUID,
        now: datetime,
        seat: bool,
    ) -> Participation:
        values: dict[str, object] = {
            "decision": decision.value,
            "decided_by": decided_by,
            "decided_at": now,
            "updated_at": now,
        }
        if decision is Decision.DECLINED:
            values["status"] = ParticipationStatus.DECLINED.value
        elif seat:
            values["status"] = _GOING
            values["joined_at"] = now
        model = await self._session.scalar(
            update(ParticipationModel)
            .where(ParticipationModel.id == participation_id)
            .values(**values)
            .returning(ParticipationModel)
            .execution_options(populate_existing=True)
        )
        if model is None:
            raise LookupError(participation_id)
        return to_participation(model)

    async def add_override_log(
        self,
        *,
        organizer_id: UUID,
        user_id: UUID,
        event_id: UUID,
        participation_id: UUID,
        action: OverrideAction,
        now: datetime,
    ) -> None:
        self._session.add(
            RestrictionOverrideLogModel(
                organizer_id=organizer_id,
                user_id=user_id,
                event_id=event_id,
                participation_id=participation_id,
                action=action.value,
                created_at=now,
            )
        )
        await self._session.flush()

    async def add_participation(self, participation: Participation) -> None:
        self._session.add(
            ParticipationModel(
                id=participation.id,
                event_id=participation.event_id,
                user_id=participation.user_id,
                status=participation.status.value,
                join_path=participation.join_path.value,
                via_reliability_restriction=participation.via_reliability_restriction,
                requested_at=participation.requested_at,
                decision=None if participation.decision is None else participation.decision.value,
                decided_by=participation.decided_by,
                decided_at=participation.decided_at,
                expiry_reason=None
                if participation.expiry_reason is None
                else participation.expiry_reason.value,
                joined_at=participation.joined_at,
                left_at=participation.left_at,
                end_reason=None
                if participation.end_reason is None
                else participation.end_reason.value,
                late_withdrawal=participation.late_withdrawal,
                created_at=participation.created_at,
            )
        )
        await self._session.flush()

    async def add_going(self, event_id: UUID) -> None:
        await self._session.execute(
            update(ParticipationEventCounterModel)
            .where(ParticipationEventCounterModel.event_id == event_id)
            .values(going_count=ParticipationEventCounterModel.going_count + 1)
        )

    async def cancel_request(self, participation_id: UUID, now: datetime) -> Participation:
        model = await self._session.scalar(
            update(ParticipationModel)
            .where(ParticipationModel.id == participation_id)
            .values(status=ParticipationStatus.CANCELLED.value, updated_at=now)
            .returning(ParticipationModel)
            .execution_options(populate_existing=True)
        )
        if model is None:
            raise LookupError(participation_id)
        return to_participation(model)

    async def remove_going(self, event_id: UUID) -> None:
        await self._session.execute(
            update(ParticipationEventCounterModel)
            .where(ParticipationEventCounterModel.event_id == event_id)
            .values(going_count=ParticipationEventCounterModel.going_count - 1)
        )

    async def end_participation(
        self,
        participation_id: UUID,
        *,
        end_reason: EndReason,
        late_withdrawal: bool,
        now: datetime,
    ) -> Participation:
        model = await self._session.scalar(
            update(ParticipationModel)
            .where(ParticipationModel.id == participation_id)
            .values(
                status=ParticipationStatus.LEFT.value,
                left_at=now,
                end_reason=end_reason.value,
                late_withdrawal=late_withdrawal,
                updated_at=now,
            )
            .returning(ParticipationModel)
            .execution_options(populate_existing=True)
        )
        if model is None:
            raise LookupError(participation_id)
        return to_participation(model)

    async def complete_promoted_request(
        self, participation_id: UUID, now: datetime, join_path: JoinPath
    ) -> Participation:
        model = await self._session.scalar(
            update(ParticipationModel)
            .where(ParticipationModel.id == participation_id)
            .values(
                status=_GOING,
                join_path=join_path.value,
                joined_at=now,
                updated_at=now,
            )
            .returning(ParticipationModel)
            .execution_options(populate_existing=True)
        )
        if model is None:
            raise LookupError(participation_id)
        return to_participation(model)

    async def confirm_attendance(
        self, participation: Participation, *, source: ConfirmationSource, now: datetime
    ) -> Confirmation:
        values = {
            "status": _CONFIRMED,
            "source": source.value,
            "confirmed_at": now,
            "reset_at": None,
            "updated_at": now,
        }
        model = await self._session.scalar(
            insert(AttendanceConfirmationModel)
            .values(
                id=uuid4(),
                participation_id=participation.id,
                event_id=participation.event_id,
                user_id=participation.user_id,
                **values,
            )
            .on_conflict_do_update(index_elements=["participation_id"], set_=values)
            .returning(AttendanceConfirmationModel)
            .execution_options(populate_existing=True)
        )
        if model is None:
            raise LookupError(participation.id)
        return to_confirmation(model)

    async def add_waiting_entry(self, entry: WaitingEntry) -> None:
        self._session.add(
            WaitlistEntryModel(
                id=entry.id,
                event_id=entry.event_id,
                user_id=entry.user_id,
                participation_id=entry.participation_id,
                status=_WAITING,
                is_priority=entry.is_priority,
                created_at=entry.created_at,
            )
        )
        await self._session.flush()

    async def get_waiting_head(self, event_id: UUID) -> WaitingEntry | None:
        model = await self._session.scalar(
            select(WaitlistEntryModel)
            .where(WaitlistEntryModel.event_id == event_id, WaitlistEntryModel.status == _WAITING)
            .order_by(
                WaitlistEntryModel.is_priority.desc(),
                WaitlistEntryModel.created_at,
                WaitlistEntryModel.id,
            )
            .limit(1)
            .execution_options(populate_existing=True)
        )
        return None if model is None else to_waiting_entry(model, 1)

    async def close_waiting_entry(
        self, entry_id: UUID, status: WaitlistStatus, now: datetime
    ) -> None:
        await self._session.execute(
            update(WaitlistEntryModel)
            .where(WaitlistEntryModel.id == entry_id, WaitlistEntryModel.status == _WAITING)
            .values(status=status.value, ended_at=now)
        )

    async def add_counter(self, counter: EventCounter) -> None:
        self._session.add(
            ParticipationEventCounterModel(
                event_id=counter.event_id,
                organizer_id=counter.organizer_id,
                capacity=counter.capacity,
                going_count=counter.going_count,
                start_at=counter.start_at,
                end_at=counter.end_at,
                last_material_change_at=counter.last_material_change_at,
                joinable=counter.joinable,
            )
        )
        await self._session.flush()

    async def update_counter_terms(
        self,
        event_id: UUID,
        *,
        capacity: int,
        start_at: datetime,
        end_at: datetime,
        material_change_at: datetime | None,
    ) -> None:
        values: dict[str, object] = {"capacity": capacity, "start_at": start_at, "end_at": end_at}
        if material_change_at is not None:
            values["last_material_change_at"] = material_change_at
        await self._session.execute(
            update(ParticipationEventCounterModel)
            .where(ParticipationEventCounterModel.event_id == event_id)
            .values(**values)
        )

    async def set_counter_joinable(self, event_id: UUID, joinable: bool) -> None:
        await self._session.execute(
            update(ParticipationEventCounterModel)
            .where(ParticipationEventCounterModel.event_id == event_id)
            .values(joinable=joinable)
        )

    async def mark_counter_cancelled(self, event_id: UUID, now: datetime) -> None:
        await self._session.execute(
            update(ParticipationEventCounterModel)
            .where(
                ParticipationEventCounterModel.event_id == event_id,
                ParticipationEventCounterModel.cancelled_at.is_(None),
            )
            .values(cancelled_at=now)
        )

    async def mark_start_processed(
        self, event_id: UUID, *, going_count_at_start: int, now: datetime
    ) -> None:
        await self._session.execute(
            update(ParticipationEventCounterModel)
            .where(ParticipationEventCounterModel.event_id == event_id)
            .values(going_count_at_start=going_count_at_start, start_processed_at=now)
        )

    async def list_start_due(self, now: datetime, limit: int) -> Sequence[UUID]:
        rows = await self._session.scalars(
            select(ParticipationEventCounterModel.event_id)
            .where(
                ParticipationEventCounterModel.start_at <= now,
                ParticipationEventCounterModel.start_processed_at.is_(None),
                ParticipationEventCounterModel.cancelled_at.is_(None),
            )
            .order_by(ParticipationEventCounterModel.start_at)
            .limit(limit)
        )
        return list(rows)

    async def expire_pending_requests(
        self, event_id: UUID, reason: ExpiryReason, now: datetime
    ) -> Sequence[Participation]:
        rows = await self._session.scalars(
            update(ParticipationModel)
            .where(ParticipationModel.event_id == event_id, ParticipationModel.status == _PENDING)
            .values(
                status=ParticipationStatus.EXPIRED.value,
                expiry_reason=reason.value,
                updated_at=now,
            )
            .returning(ParticipationModel)
            .execution_options(populate_existing=True)
        )
        expired = [to_participation(model) for model in rows]
        return sorted(expired, key=lambda item: (item.requested_at or item.created_at, item.id))

    async def close_waiting_entries(
        self, event_id: UUID, reason: ExpiryReason, now: datetime
    ) -> Sequence[WaitingEntry]:
        queue = waiting_queue().where(WaitlistEntryModel.event_id == event_id).subquery()
        rows = await self._session.execute(select(queue).order_by(queue.c.position))
        entries = [_queue_row_to_entry(row) for row in rows]
        if entries:
            await self._session.execute(
                update(WaitlistEntryModel)
                .where(
                    WaitlistEntryModel.id.in_([entry.id for entry in entries]),
                    WaitlistEntryModel.status == _WAITING,
                )
                .values(status=WaitlistStatus.CLOSED.value, ended_at=now, close_reason=reason.value)
            )
        return entries

    async def reset_confirmations(self, event_id: UUID, now: datetime) -> Sequence[UUID]:
        going = select(ParticipationModel.id).where(
            ParticipationModel.event_id == event_id, ParticipationModel.status == _GOING
        )
        rows = await self._session.scalars(
            update(AttendanceConfirmationModel)
            .where(
                AttendanceConfirmationModel.event_id == event_id,
                AttendanceConfirmationModel.status == _CONFIRMED,
                AttendanceConfirmationModel.participation_id.in_(going),
            )
            .values(status=ConfirmationStatus.RESET.value, reset_at=now, updated_at=now)
            .returning(AttendanceConfirmationModel.user_id)
        )
        return sorted(rows, key=str)
