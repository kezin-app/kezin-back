"""`OpenMattersReader`: users holds the data of a user's open matters through an erasure
(reports.md §5.1, §7; BRQ-02 A8, S6; BRQ-13 A11; BRQ-11 R9). Reads only."""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.open_matters import OpenMatter
from app.modules.reports.domain.enums import CaseStatus, TargetType
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ReportCaseEvidenceModel,
    ReportCaseModel,
    ReportCasePoliceReportModel,
    ReportTargetSnapshotModel,
)

C = ReportCaseModel
# target type -> (module that holds the data, object type)
_HELD_TARGETS: dict[str, tuple[str, str]] = {
    TargetType.INVITATION.value: ("invitations", "invitation"),
    TargetType.MESSAGE.value: ("chats", "message"),
    TargetType.AVATAR.value: ("media", "media"),
    TargetType.COVER_PHOTO.value: ("media", "media"),
    TargetType.PHOTO.value: ("media", "media"),
    TargetType.EVENT.value: ("events", "event"),
}


class ReportsOpenMattersReader:
    def __init__(
        self,
        session_for: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        clock: Clock = utc_now,
    ) -> None:
        self._session_for = session_for
        self._clock = clock

    async def get_open_matters(self, user_id: UUID) -> tuple[OpenMatter, ...]:
        """One matter per case that is not closed and has the user as reporter or target owner,
        and per closed case still inside its retention with a police report: the objects of its
        target and, as `media`, its evidence and snapshot images. Reports' own rows are never
        erased by the user's deletion before `retention_until` (D-E10-4)."""
        async with self._session_for() as session:
            return await self._matters(session, user_id)

    async def is_linked_case(self, user_id: UUID, case_id: UUID) -> bool:
        """The case is one `get_open_matters` covers, whether or not it holds anything: a case
        about a user or the platform without images holds nothing, but links its parties."""
        async with self._session_for() as session:
            found = await session.execute(
                select(C.id).where(C.id == case_id, self._is_open_for(user_id, self._clock()))
            )
            return found.first() is not None

    @staticmethod
    def _is_open_for(user_id: UUID, now: datetime) -> ColumnElement[bool]:
        has_police_report = exists().where(ReportCasePoliceReportModel.case_id == C.id)
        return and_(
            or_(C.reporter_user_id == user_id, C.target_owner_user_id == user_id),
            or_(
                C.status != CaseStatus.CLOSED.value,
                (C.retention_until > now) & has_police_report,
            ),
        )

    async def _matters(self, session: AsyncSession, user_id: UUID) -> tuple[OpenMatter, ...]:
        cases = (
            (
                await session.execute(
                    select(C)
                    .where(self._is_open_for(user_id, self._clock()))
                    .order_by(C.created_at, C.id)
                )
            )
            .scalars()
            .all()
        )
        matters: list[OpenMatter] = []
        for case in cases:
            held = _HELD_TARGETS.get(case.target_type)
            if held is not None and case.target_id is not None:
                matters.append(OpenMatter(case.id, held[0], held[1], (case.target_id,)))
            media_ids = await self._media_ids(session, case)
            if media_ids:
                matters.append(OpenMatter(case.id, "media", "media", media_ids))
        return tuple(matters)

    async def _media_ids(self, session: AsyncSession, case: ReportCaseModel) -> tuple[UUID, ...]:
        ids: list[UUID] = list(
            (
                await session.execute(
                    select(ReportCaseEvidenceModel.media_id)
                    .where(ReportCaseEvidenceModel.case_id == case.id)
                    .order_by(ReportCaseEvidenceModel.position)
                )
            ).scalars()
        )
        if case.snapshot_id is not None:
            snapshot = (
                await session.execute(
                    select(ReportTargetSnapshotModel.media_ids).where(
                        ReportTargetSnapshotModel.id == case.snapshot_id
                    )
                )
            ).scalar_one_or_none()
            ids.extend(snapshot or [])
        return tuple(dict.fromkeys(ids))
