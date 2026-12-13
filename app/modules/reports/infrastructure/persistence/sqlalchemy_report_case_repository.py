from collections.abc import Sequence
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.domain.entities import CaseRecord, NewCase, NewCaseSnapshot
from app.modules.reports.domain.enums import (
    CaseKind,
    CaseStatus,
    Category,
    GroupKind,
    GroupStatus,
    TargetType,
)
from app.modules.reports.domain.interfaces.repositories import OpenCaseConflictError
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ReportCaseEvidenceModel,
    ReportCaseGroupModel,
    ReportCaseModel,
    ReportCaseStatusHistoryModel,
    ReportTargetSnapshotModel,
)

_GROUPED_KINDS = (CaseKind.REPORT.value, CaseKind.GUEST_COMPLAINT.value)


def _record(model: ReportCaseModel) -> CaseRecord:
    return CaseRecord(
        id=model.id,
        case_number=model.case_number,
        kind=CaseKind(model.kind),
        status=CaseStatus(model.status),
        created_at=model.created_at,
        due_at=model.due_at,
        review_due_at=model.review_due_at,
    )


class SqlAlchemyReportCaseRepository:
    """Cases of reports in the caller's transaction; it never commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_open_report(
        self,
        reporter_user_id: UUID,
        target_type: TargetType,
        target_id: UUID | None,
        category: Category,
    ) -> CaseRecord | None:
        statement = select(ReportCaseModel).where(
            ReportCaseModel.kind == CaseKind.REPORT.value,
            ReportCaseModel.reporter_user_id == reporter_user_id,
            ReportCaseModel.target_type == target_type.value,
            ReportCaseModel.status != CaseStatus.CLOSED.value,
        )
        if target_id is None:
            statement = statement.where(ReportCaseModel.target_id.is_(None))
        else:
            statement = statement.where(ReportCaseModel.target_id == target_id)
        if target_type is not TargetType.MESSAGE:
            statement = statement.where(ReportCaseModel.category == category.value)
        model = (await self._session.execute(statement.limit(1))).scalar_one_or_none()
        return None if model is None else _record(model)

    async def add_case(
        self,
        case: NewCase,
        snapshot: NewCaseSnapshot | None,
        evidence_media_ids: Sequence[UUID],
    ) -> CaseRecord:
        try:
            async with self._session.begin_nested():
                if snapshot is not None:
                    self._session.add(
                        ReportTargetSnapshotModel(
                            id=snapshot.id,
                            target_type=snapshot.target_type.value,
                            target_id=snapshot.target_id,
                            owner_user_id=snapshot.owner_user_id,
                            title=snapshot.title[:200],
                            payload=snapshot.payload,
                            media_ids=list(snapshot.media_ids),
                            captured_at=snapshot.captured_at,
                        )
                    )
                    await self._session.flush()
                self._session.add(_case_model(case))
                await self._session.flush()
                self._session.add(
                    ReportCaseStatusHistoryModel(
                        id=uuid4(),
                        case_id=case.id,
                        status=case.status.value,
                        occurred_at=case.created_at,
                    )
                )
                for position, media_id in enumerate(evidence_media_ids, start=1):
                    self._session.add(
                        ReportCaseEvidenceModel(
                            case_id=case.id, media_id=media_id, position=position
                        )
                    )
                await self._session.flush()
        except IntegrityError as error:
            raise OpenCaseConflictError from error
        return CaseRecord(
            id=case.id,
            case_number=case.case_number,
            kind=case.kind,
            status=case.status,
            created_at=case.created_at,
            due_at=case.due_at,
            review_due_at=case.review_due_at,
        )

    async def group_on_sender(
        self, case_id: UUID, sender_user_id: UUID | None, due_at: datetime
    ) -> None:
        if sender_user_id is None:
            return
        case = await self._session.get(ReportCaseModel, case_id)
        if case is None:
            return
        group = await self._open_sender_group(sender_user_id)
        if group is None:
            group = await self._create_sender_group(sender_user_id, due_at)
        elif group.nearest_due_at > due_at:
            group.nearest_due_at = due_at
        case.group_id = group.id
        await self._session.flush()

    async def count_invitation_spam(self, sender_user_id: UUID, since: datetime) -> int:
        return int(
            (
                await self._session.execute(
                    select(func.count())
                    .select_from(ReportCaseModel)
                    .where(
                        ReportCaseModel.target_owner_user_id == sender_user_id,
                        ReportCaseModel.target_type == TargetType.INVITATION.value,
                        ReportCaseModel.category == Category.R11.value,
                        ReportCaseModel.created_at >= since,
                    )
                )
            ).scalar_one()
        )

    async def _open_sender_group(self, sender_user_id: UUID) -> ReportCaseGroupModel | None:
        return (
            await self._session.execute(
                select(ReportCaseGroupModel)
                .where(
                    ReportCaseGroupModel.kind == GroupKind.INVITATION_SENDER.value,
                    ReportCaseGroupModel.subject_user_id == sender_user_id,
                    ReportCaseGroupModel.status == GroupStatus.OPEN.value,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

    async def _create_sender_group(
        self, sender_user_id: UUID, due_at: datetime
    ) -> ReportCaseGroupModel:
        group = ReportCaseGroupModel(
            id=uuid4(),
            kind=GroupKind.INVITATION_SENDER.value,
            target_type=None,
            target_id=None,
            subject_user_id=sender_user_id,
            status=GroupStatus.OPEN.value,
            nearest_due_at=due_at,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(group)
                await self._session.flush()
        except IntegrityError:
            existing = await self._open_sender_group(sender_user_id)
            if existing is None:
                raise
            return existing
        return group

    async def group_on_target(
        self, case_id: UUID, target_type: TargetType, target_id: UUID, owner_user_id: UUID | None
    ) -> None:
        case = await self._session.get(ReportCaseModel, case_id)
        if case is None:
            return
        group = await self._open_group(target_type, target_id)
        others = list(
            (
                await self._session.execute(
                    select(ReportCaseModel)
                    .where(
                        ReportCaseModel.target_type == target_type.value,
                        ReportCaseModel.target_id == target_id,
                        ReportCaseModel.kind.in_(_GROUPED_KINDS),
                        ReportCaseModel.status != CaseStatus.CLOSED.value,
                        ReportCaseModel.id != case_id,
                    )
                    .with_for_update()
                )
            ).scalars()
        )
        if group is None and not others:
            return
        nearest = min([case.due_at, *(other.due_at for other in others)])
        if group is None:
            group = await self._create_group(target_type, target_id, owner_user_id, nearest)
        elif group.nearest_due_at > nearest:
            group.nearest_due_at = nearest
        for member in (case, *others):
            member.group_id = group.id
        await self._session.flush()

    async def _open_group(
        self, target_type: TargetType, target_id: UUID
    ) -> ReportCaseGroupModel | None:
        return (
            await self._session.execute(
                select(ReportCaseGroupModel)
                .where(
                    ReportCaseGroupModel.kind == GroupKind.TARGET.value,
                    ReportCaseGroupModel.target_type == target_type.value,
                    ReportCaseGroupModel.target_id == target_id,
                    ReportCaseGroupModel.status == GroupStatus.OPEN.value,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

    async def _create_group(
        self,
        target_type: TargetType,
        target_id: UUID,
        owner_user_id: UUID | None,
        nearest_due_at: datetime,
    ) -> ReportCaseGroupModel:
        group = ReportCaseGroupModel(
            id=uuid4(),
            kind=GroupKind.TARGET.value,
            target_type=target_type.value,
            target_id=target_id,
            subject_user_id=owner_user_id,
            status=GroupStatus.OPEN.value,
            nearest_due_at=nearest_due_at,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(group)
                await self._session.flush()
        except IntegrityError:
            # Another request opened the group first; join it.
            existing = await self._open_group(target_type, target_id)
            if existing is None:
                raise
            return existing
        return group


def _case_model(case: NewCase) -> ReportCaseModel:
    return ReportCaseModel(
        id=case.id,
        case_number=case.case_number,
        kind=case.kind.value,
        received_at=case.received_at or case.created_at,
        source=case.source.value,
        reporter_user_id=case.reporter_user_id,
        reporter_email=case.reporter_email,
        target_type=case.target_type.value,
        target_id=case.target_id,
        target_owner_user_id=case.target_owner_user_id,
        snapshot_id=case.snapshot_id,
        category=None if case.category is None else case.category.value,
        severity=None if case.severity is None else case.severity.value,
        description=case.description,
        happened_offline=case.happened_offline,
        offline_date=case.offline_date,
        contact_allowed=case.contact_allowed,
        is_depicted_person=case.is_depicted_person,
        status=case.status.value,
        due_at=case.due_at,
        triage_due_at=case.triage_due_at,
        target_due_at=case.target_due_at,
        review_due_at=case.review_due_at,
        created_at=case.created_at,
        updated_at=case.created_at,
        appeal_subject_type=(
            None if case.appeal_subject_type is None else case.appeal_subject_type.value
        ),
        appeal_of_case_id=case.appeal_of_case_id,
        appeal_of_action_id=case.appeal_of_action_id,
        appeal_of_automated_decision_id=case.appeal_of_automated_decision_id,
        review_round=case.review_round,
    )
