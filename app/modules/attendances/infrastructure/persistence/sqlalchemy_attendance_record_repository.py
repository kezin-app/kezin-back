from collections.abc import Sequence
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.attendances.domain.entities import (
    AttendanceRecord,
    CorrectionLogEntry,
    LoggedCorrection,
)
from app.modules.attendances.domain.enums import (
    AttendanceMethod,
    CorrectionAction,
    CorrectionActorKind,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceCorrectionLogModel,
    AttendanceRecordModel,
)

_METHOD_RANK = {method: rank for rank, method in enumerate(AttendanceMethod)}


def record_from_model(model: AttendanceRecordModel) -> AttendanceRecord:
    return AttendanceRecord(
        id=model.id,
        event_id=model.event_id,
        user_id=model.user_id,
        is_author=model.is_author,
        methods=frozenset(AttendanceMethod(method) for method in model.methods),
        created_at=model.created_at,
        created_by=model.created_by,
        removed_at=model.removed_at,
        updated_at=model.updated_at,
    )


class SqlAlchemyAttendanceRecordRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_active(self, event_id: UUID, user_id: UUID) -> AttendanceRecord | None:
        model = (
            await self._session.execute(
                select(AttendanceRecordModel).where(
                    AttendanceRecordModel.event_id == event_id,
                    AttendanceRecordModel.user_id == user_id,
                    AttendanceRecordModel.removed_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        return None if model is None else record_from_model(model)

    async def count_active(self, event_id: UUID, *, include_author: bool) -> int:
        statement = (
            select(func.count())
            .select_from(AttendanceRecordModel)
            .where(
                AttendanceRecordModel.event_id == event_id,
                AttendanceRecordModel.removed_at.is_(None),
            )
        )
        if not include_author:
            statement = statement.where(AttendanceRecordModel.is_author.is_(False))
        return int((await self._session.execute(statement)).scalar_one())

    async def insert_record(
        self,
        *,
        event_id: UUID,
        user_id: UUID,
        method: AttendanceMethod,
        created_by: UUID,
        now: datetime,
    ) -> AttendanceRecord | None:
        model = (
            await self._session.execute(
                insert(AttendanceRecordModel)
                .values(
                    id=uuid4(),
                    event_id=event_id,
                    user_id=user_id,
                    is_author=False,
                    methods=[method.value],
                    created_at=now,
                    created_by=created_by,
                    updated_at=now,
                )
                .on_conflict_do_nothing(
                    index_elements=["event_id", "user_id"],
                    index_where=text("removed_at IS NULL"),
                )
                .returning(AttendanceRecordModel)
            )
        ).scalar_one_or_none()
        return None if model is None else record_from_model(model)

    async def add_method(
        self, record_id: UUID, *, method: AttendanceMethod, now: datetime
    ) -> AttendanceRecord:
        model = (
            await self._session.execute(
                update(AttendanceRecordModel)
                .where(
                    AttendanceRecordModel.id == record_id,
                    AttendanceRecordModel.removed_at.is_(None),
                )
                .values(
                    methods=func.array_append(
                        func.array_remove(AttendanceRecordModel.methods, method.value),
                        method.value,
                    ),
                    updated_at=now,
                )
                .returning(AttendanceRecordModel)
                # The record may already sit in the identity map (`get_active`); without
                # `populate_existing` the returned object would keep the methods before the merge.
                .execution_options(synchronize_session=False, populate_existing=True)
            )
        ).scalar_one()
        return record_from_model(model)

    async def remove_record(self, record_id: UUID, *, now: datetime) -> AttendanceRecord | None:
        model = (
            await self._session.execute(
                update(AttendanceRecordModel)
                .where(
                    AttendanceRecordModel.id == record_id,
                    AttendanceRecordModel.removed_at.is_(None),
                )
                .values(removed_at=now, updated_at=now)
                .returning(AttendanceRecordModel)
                # As in `add_method`: the identity map may hold the record as it was read.
                .execution_options(synchronize_session=False, populate_existing=True)
            )
        ).scalar_one_or_none()
        return None if model is None else record_from_model(model)

    async def list_active(self, event_id: UUID) -> Sequence[AttendanceRecord]:
        models = await self._session.scalars(
            select(AttendanceRecordModel)
            .where(
                AttendanceRecordModel.event_id == event_id,
                AttendanceRecordModel.removed_at.is_(None),
            )
            .order_by(AttendanceRecordModel.user_id)
        )
        return [record_from_model(model) for model in models]

    async def insert_author_record(
        self, *, event_id: UUID, organizer_id: UUID, now: datetime
    ) -> UUID | None:
        result = await self._session.execute(
            insert(AttendanceRecordModel)
            .values(
                id=uuid4(),
                event_id=event_id,
                user_id=organizer_id,
                is_author=True,
                methods=[AttendanceMethod.AUTHOR.value],
                created_at=now,
                created_by=organizer_id,
                updated_at=now,
            )
            .on_conflict_do_nothing(
                index_elements=["event_id", "user_id"],
                index_where=text("removed_at IS NULL"),
            )
            .returning(AttendanceRecordModel.id)
        )
        return result.scalar_one_or_none()

    async def add_correction_log(self, entry: CorrectionLogEntry) -> None:
        self._session.add(
            AttendanceCorrectionLogModel(
                id=uuid4(),
                record_id=entry.record_id,
                event_id=entry.event_id,
                user_id=entry.user_id,
                actor_id=entry.actor_id,
                actor_kind=entry.actor_kind.value,
                action=entry.action.value,
                method=entry.method.value,
                reason=entry.reason,
                case_id=entry.case_id,
                created_at=entry.created_at,
            )
        )
        await self._session.flush()

    async def list_correction_logs(self, event_id: UUID) -> Sequence[LoggedCorrection]:
        rows = await self._session.scalars(
            select(AttendanceCorrectionLogModel)
            .where(AttendanceCorrectionLogModel.event_id == event_id)
            .order_by(AttendanceCorrectionLogModel.created_at, AttendanceCorrectionLogModel.id)
        )
        logged = [
            LoggedCorrection(
                id=row.id,
                entry=CorrectionLogEntry(
                    record_id=row.record_id,
                    event_id=row.event_id,
                    user_id=row.user_id,
                    actor_id=row.actor_id,
                    actor_kind=CorrectionActorKind(row.actor_kind),
                    action=CorrectionAction(row.action),
                    method=AttendanceMethod(row.method),
                    created_at=row.created_at,
                    reason=row.reason,
                    case_id=row.case_id,
                ),
            )
            for row in rows
        ]
        # The rows of one removal share `created_at`; list them in method order, not by random id.
        return sorted(
            logged, key=lambda log: (log.entry.created_at, _METHOD_RANK[log.entry.method])
        )

    async def list_participant_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        rows = await self._session.scalars(
            select(AttendanceRecordModel.user_id)
            .where(
                AttendanceRecordModel.event_id == event_id,
                AttendanceRecordModel.removed_at.is_(None),
                AttendanceRecordModel.is_author.is_(False),
            )
            .order_by(AttendanceRecordModel.user_id)
        )
        return list(rows)
