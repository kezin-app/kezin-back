from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    Select,
    String,
    case,
    cast,
    false,
    func,
    literal,
    null,
    select,
    union_all,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.paging import sort_admin_query
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.participations.domain.entities import AdminParticipationRow
from app.modules.participations.domain.enums import (
    AdminParticipationKind,
    ConfirmationStatus,
    EndReason,
    JoinPath,
    ParticipationStatus,
    WaitlistStatus,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    AttendanceConfirmationModel,
    ParticipationEventCounterModel,
    ParticipationModel,
    WaitlistEntryModel,
)


def _participations(user_id: UUID) -> Select:
    # Only an accepted participation (going, or left after going) can be confirmed; a request
    # that was never accepted has no confirmation state (Decision D4 of story 15-12).
    accepted = ParticipationModel.status.in_(
        (ParticipationStatus.GOING.value, ParticipationStatus.LEFT.value)
    )
    confirmed = case(
        (
            accepted,
            func.coalesce(
                AttendanceConfirmationModel.status == ConfirmationStatus.CONFIRMED.value, false()
            ),
        ),
        else_=cast(null(), Boolean),
    )
    return (
        select(
            ParticipationModel.id.label("id"),
            literal(AdminParticipationKind.PARTICIPATION.value, String).label("kind"),
            ParticipationModel.event_id.label("event_id"),
            ParticipationModel.status.label("status"),
            ParticipationModel.join_path.label("join_path"),
            confirmed.label("confirmed"),
            ParticipationModel.late_withdrawal.label("late_withdrawal"),
            ParticipationModel.via_reliability_restriction.label("via_reliability_restriction"),
            ParticipationModel.end_reason.label("end_reason"),
            ParticipationModel.created_at.label("created_at"),
            ParticipationModel.joined_at.label("joined_at"),
            ParticipationModel.left_at.label("left_at"),
        )
        .outerjoin(
            AttendanceConfirmationModel,
            AttendanceConfirmationModel.participation_id == ParticipationModel.id,
        )
        .where(ParticipationModel.user_id == user_id)
    )


def _waitlist_entries(user_id: UUID) -> Select:
    left_at = case(
        (WaitlistEntryModel.status == WaitlistStatus.LEFT.value, WaitlistEntryModel.ended_at),
        else_=cast(null(), DateTime(timezone=True)),
    )
    return select(
        WaitlistEntryModel.id.label("id"),
        literal(AdminParticipationKind.WAITLIST_ENTRY.value, String).label("kind"),
        WaitlistEntryModel.event_id.label("event_id"),
        WaitlistEntryModel.status.label("status"),
        cast(null(), String).label("join_path"),
        cast(null(), Boolean).label("confirmed"),
        false().label("late_withdrawal"),
        false().label("via_reliability_restriction"),
        cast(null(), String).label("end_reason"),
        WaitlistEntryModel.created_at.label("created_at"),
        cast(null(), DateTime(timezone=True)).label("joined_at"),
        left_at.label("left_at"),
    ).where(WaitlistEntryModel.user_id == user_id)


def _rows_of(user_id: UUID, kind: AdminParticipationKind | None) -> Any:
    parts = []
    if kind in (None, AdminParticipationKind.PARTICIPATION):
        parts.append(_participations(user_id))
    if kind in (None, AdminParticipationKind.WAITLIST_ENTRY):
        parts.append(_waitlist_entries(user_id))
    return union_all(*parts).subquery("admin_participation_rows")


def _to_row(row: Any) -> AdminParticipationRow:
    return AdminParticipationRow(
        id=row.id,
        kind=AdminParticipationKind(row.kind),
        event_id=row.event_id,
        status=row.status,
        join_path=JoinPath(row.join_path) if row.join_path else None,
        confirmed=row.confirmed,
        late_withdrawal=row.late_withdrawal,
        via_reliability_restriction=row.via_reliability_restriction,
        end_reason=EndReason(row.end_reason) if row.end_reason else None,
        created_at=row.created_at,
        joined_at=row.joined_at,
        left_at=row.left_at,
    )


class SqlAlchemyAdminParticipationRepository:
    """Participations and Waitlist entries of one user as one list (UNION ALL), for staff."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_user_page(
        self,
        user_id: UUID,
        kind: AdminParticipationKind | None,
        *,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[Sequence[AdminParticipationRow], int]:
        rows = _rows_of(user_id, kind)
        params = PaginationParams(
            page_number=1, limit=limit, sorting_method=sorting_method, sort_key=sort_key
        )
        statement = sort_admin_query(
            select(rows).outerjoin(
                ParticipationEventCounterModel,
                ParticipationEventCounterModel.event_id == rows.c.event_id,
            ),
            params,
            {
                "created_at": rows.c.created_at,
                "event_start_at": ParticipationEventCounterModel.start_at,
            },
            tie_breakers=(rows.c.created_at, rows.c.id),
        )
        total = await self._session.scalar(select(func.count()).select_from(rows))
        result = await self._session.execute(statement.offset(offset).limit(limit))
        return [_to_row(row) for row in result], total or 0
