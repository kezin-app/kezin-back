"""`PersonalDataExportProvider` of participations (`participations.md` §5.1, `_ports.md`;
BRQ-02 S6.1, R8, AC10).

The user's own rows only: participations and join requests, waiting entries, attendance
confirmations, reliability samples and approval-only restrictions. Other people never appear:
the deciding Organizer (`decided_by`) and the override logs, which name the Organizer, are
left out. The export job passes no session, so the provider opens one read session per call
and never writes. Bound in `app/core/dependencies.py` and listed in `EXPECTED_EXPORT_MODULES`.
"""

from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    AttendanceConfirmationModel,
    ParticipationModel,
    ReliabilityRestrictionModel,
    ReliabilitySampleModel,
    WaitlistEntryModel,
)


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


class ParticipationsPersonalDataExportReader:
    module = "participations"

    def __init__(self, sessions: Callable[[], AbstractAsyncContextManager[AsyncSession]]) -> None:
        self._sessions = sessions

    async def export_user_data(self, user_id: UUID) -> Mapping[str, object]:
        try:
            async with self._sessions() as session:
                section = await self._export(session, user_id)
                await session.rollback()
        except SQLAlchemyError as exc:
            raise DependencyUnavailableError("database") from exc
        return section

    async def _export(self, session: AsyncSession, user_id: UUID) -> Mapping[str, object]:
        participations = await _rows(
            session,
            ParticipationModel,
            ParticipationModel.user_id == user_id,
            ParticipationModel.created_at,
        )
        entries = await _rows(
            session,
            WaitlistEntryModel,
            WaitlistEntryModel.user_id == user_id,
            WaitlistEntryModel.created_at,
        )
        confirmations = await _rows(
            session,
            AttendanceConfirmationModel,
            AttendanceConfirmationModel.user_id == user_id,
            AttendanceConfirmationModel.confirmed_at,
        )
        samples = await _rows(
            session,
            ReliabilitySampleModel,
            ReliabilitySampleModel.user_id == user_id,
            ReliabilitySampleModel.event_start_at,
        )
        restrictions = await _rows(
            session,
            ReliabilityRestrictionModel,
            ReliabilityRestrictionModel.user_id == user_id,
            ReliabilityRestrictionModel.applied_at,
        )
        return {
            "participations": [_participation(row) for row in participations],
            "waitlist_entries": [_entry(row) for row in entries],
            "attendance_confirmations": [_confirmation(row) for row in confirmations],
            "reliability_samples": [_sample(row) for row in samples],
            "approval_only_restrictions": [_restriction(row) for row in restrictions],
        }


async def _rows(session: AsyncSession, model: Any, condition: Any, order: Any) -> list[Any]:
    return list(await session.scalars(select(model).where(condition).order_by(order)))


def _participation(row: ParticipationModel) -> dict[str, object]:
    return {
        "event_id": str(row.event_id),
        "status": row.status,
        "join_path": row.join_path,
        "via_reliability_restriction": row.via_reliability_restriction,
        "requested_at": _iso(row.requested_at),
        "decision": row.decision,
        "decided_at": _iso(row.decided_at),
        "expiry_reason": row.expiry_reason,
        "joined_at": _iso(row.joined_at),
        "left_at": _iso(row.left_at),
        "end_reason": row.end_reason,
        "late_withdrawal": row.late_withdrawal,
        "created_at": row.created_at.isoformat(),
    }


def _entry(row: WaitlistEntryModel) -> dict[str, object]:
    return {
        "event_id": str(row.event_id),
        "status": row.status,
        "is_priority": row.is_priority,
        "created_at": row.created_at.isoformat(),
        "ended_at": _iso(row.ended_at),
        "close_reason": row.close_reason,
    }


def _confirmation(row: AttendanceConfirmationModel) -> dict[str, object]:
    return {
        "event_id": str(row.event_id),
        "status": row.status,
        "source": row.source,
        "confirmed_at": row.confirmed_at.isoformat(),
        "reset_at": _iso(row.reset_at),
    }


def _sample(row: ReliabilitySampleModel) -> dict[str, object]:
    return {
        "event_id": str(row.event_id),
        "event_start_at": row.event_start_at.isoformat(),
        "attended": row.attended,
        "counted": row.counted,
    }


def _restriction(row: ReliabilityRestrictionModel) -> dict[str, object]:
    return {
        "status": row.status,
        "source": row.source,
        "reason_code": row.reason_code,
        "metric_percent": row.metric_percent,
        "confirmations_count": row.confirmations_count,
        "applied_at": row.applied_at.isoformat(),
        "ends_at": _iso(row.ends_at),
        "lifted_at": _iso(row.lifted_at),
        "lift_reason": row.lift_reason,
    }
