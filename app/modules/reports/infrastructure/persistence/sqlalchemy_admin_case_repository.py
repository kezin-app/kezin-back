from collections.abc import Sequence
from datetime import datetime
from uuid import UUID, uuid4, uuid7

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.domain.entities import (
    AdminAppealSubjectRecord,
    AdminCaseDetailRecord,
    AdminCaseState,
    AdminGroupRecord,
    AdminPartyHistoryRecord,
    AdminPoliceReportRecord,
    AdminSnapshotRecord,
    AdminTimelineRecord,
)
from app.modules.reports.domain.enums import (
    ActionType,
    AppealOutcome,
    AppealSubjectType,
    CaseKind,
    CaseOutcome,
    CaseSource,
    CaseStatus,
    Category,
    GroupKind,
    GroupStatus,
    Severity,
    TargetType,
)
from app.modules.reports.domain.rules.moderation_actions import SANCTION_ACTIONS
from app.modules.reports.infrastructure.persistence.sqlalchemy_admin_queue_repository import (
    case_list_entry,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ModerationActionModel,
    ReportCaseEvidenceModel,
    ReportCaseGroupModel,
    ReportCaseModel,
    ReportCasePoliceReportModel,
    ReportCaseStatusHistoryModel,
    ReportTargetSnapshotModel,
)

_RECENT_CASES = 10


class SqlAlchemyAdminCaseRepository:
    """Staff view and writes of one case, in the caller's transaction; it never commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_detail(self, case_id: UUID) -> AdminCaseDetailRecord | None:
        model = await self._session.get(ReportCaseModel, case_id)
        if model is None:
            return None
        snapshot = (
            None
            if model.snapshot_id is None
            else await self._session.get(ReportTargetSnapshotModel, model.snapshot_id)
        )
        evidence = (
            await self._session.execute(
                select(ReportCaseEvidenceModel.media_id)
                .where(ReportCaseEvidenceModel.case_id == case_id)
                .order_by(ReportCaseEvidenceModel.position)
            )
        ).scalars()
        history = (
            await self._session.execute(
                select(ReportCaseStatusHistoryModel)
                .where(ReportCaseStatusHistoryModel.case_id == case_id)
                .order_by(ReportCaseStatusHistoryModel.occurred_at, ReportCaseStatusHistoryModel.id)
            )
        ).scalars()
        police = (
            await self._session.execute(
                select(ReportCasePoliceReportModel)
                .where(ReportCasePoliceReportModel.case_id == case_id)
                .order_by(ReportCasePoliceReportModel.recorded_at)
            )
        ).scalars()
        return AdminCaseDetailRecord(
            id=model.id,
            case_number=model.case_number,
            kind=CaseKind(model.kind),
            source=CaseSource(model.source),
            status=CaseStatus(model.status),
            outcome=None if model.outcome is None else CaseOutcome(model.outcome),
            appeal_outcome=(
                None if model.appeal_outcome is None else AppealOutcome(model.appeal_outcome)
            ),
            category=None if model.category is None else Category(model.category),
            severity=None if model.severity is None else Severity(model.severity),
            triaged_at=model.triaged_at,
            description=model.description,
            happened_offline=model.happened_offline,
            offline_date=model.offline_date,
            contact_allowed=model.contact_allowed,
            is_depicted_person=model.is_depicted_person,
            is_bad_faith=model.is_bad_faith,
            reporter_user_id=model.reporter_user_id,
            reporter_email=model.reporter_email,
            target_type=TargetType(model.target_type),
            target_id=model.target_id,
            target_owner_user_id=model.target_owner_user_id,
            snapshot=(
                None
                if snapshot is None
                else AdminSnapshotRecord(
                    title=snapshot.title,
                    payload=dict(snapshot.payload),
                    media_ids=tuple(snapshot.media_ids),
                    captured_at=snapshot.captured_at,
                )
            ),
            evidence_media_ids=tuple(evidence),
            created_at=model.created_at,
            due_at=model.due_at,
            target_due_at=model.target_due_at,
            triage_due_at=model.triage_due_at,
            review_due_at=model.review_due_at,
            deadline_alerted_at=model.deadline_alerted_at,
            overdue_at=model.overdue_at,
            assignee_staff_id=model.assignee_staff_id,
            group=await self._group(model.group_id),
            appeal_subject=await self._appeal_subject(model),
            reply_text=model.reply_text,
            replied_at=model.replied_at,
            replied_by_staff_id=model.replied_by_staff_id,
            appeal_until=model.appeal_until,
            timeline=tuple(
                AdminTimelineRecord(CaseStatus(row.status), row.occurred_at, row.actor_staff_id)
                for row in history
            ),
            police_reports=tuple(_police_record(row) for row in police),
        )

    async def _group(self, group_id: UUID | None) -> AdminGroupRecord | None:
        if group_id is None:
            return None
        group = await self._session.get(ReportCaseGroupModel, group_id)
        if group is None:
            return None
        count = (
            await self._session.execute(
                select(func.count())
                .select_from(ReportCaseModel)
                .where(ReportCaseModel.group_id == group_id)
            )
        ).scalar_one()
        return AdminGroupRecord(
            id=group.id,
            kind=GroupKind(group.kind),
            status=GroupStatus(group.status),
            member_count=max(count, 1),
        )

    async def _appeal_subject(self, model: ReportCaseModel) -> AdminAppealSubjectRecord | None:
        if model.kind != CaseKind.APPEAL.value or model.appeal_subject_type is None:
            return None
        decided_by: UUID | None = None
        if model.appeal_of_action_id is not None:
            decided_by = (
                await self._session.execute(
                    select(ModerationActionModel.actor_staff_id).where(
                        ModerationActionModel.id == model.appeal_of_action_id
                    )
                )
            ).scalar_one_or_none()
        elif model.appeal_of_case_id is not None:
            decided_by = (
                await self._session.execute(
                    select(ReportCaseModel.replied_by_staff_id).where(
                        ReportCaseModel.id == model.appeal_of_case_id
                    )
                )
            ).scalar_one_or_none()
        return AdminAppealSubjectRecord(
            subject_type=AppealSubjectType(model.appeal_subject_type),
            case_id=model.appeal_of_case_id,
            moderation_action_id=model.appeal_of_action_id,
            automated_decision_id=model.appeal_of_automated_decision_id,
            decided_by=decided_by,
        )

    async def party_history(
        self, user_id: UUID, *, since: datetime, exclude_actions_of: Sequence[str]
    ) -> AdminPartyHistoryRecord:
        cases = ReportCaseModel
        filed = cases.reporter_user_id == user_id
        filed_reports = filed & (cases.kind == CaseKind.REPORT.value)
        filed_count = await self._count(filed_reports)
        bad_faith = await self._count(filed_reports & cases.is_bad_faith.is_(True))
        against = await self._count(cases.target_owner_user_id == user_id)
        actions = (
            await self._session.execute(
                select(func.count())
                .select_from(ModerationActionModel)
                .where(
                    ModerationActionModel.subject_user_id == user_id,
                    ModerationActionModel.created_at >= since,
                    ModerationActionModel.action_type.not_in(list(exclude_actions_of)),
                )
            )
        ).scalar_one()
        rows = (
            await self._session.execute(
                select(cases, ReportTargetSnapshotModel.title)
                .outerjoin(
                    ReportTargetSnapshotModel, ReportTargetSnapshotModel.id == cases.snapshot_id
                )
                .where(or_(filed, cases.target_owner_user_id == user_id))
                .order_by(cases.created_at.desc(), cases.id)
                .limit(_RECENT_CASES)
            )
        ).all()
        return AdminPartyHistoryRecord(
            user_id=user_id,
            reports_filed=filed_count,
            reports_filed_bad_faith=bad_faith,
            cases_against=against,
            actions_last_12_months=actions,
            recent_cases=tuple(case_list_entry(row[0], row[1]) for row in rows),
        )

    async def _count(self, condition: object) -> int:
        return int(
            (
                await self._session.execute(
                    select(func.count()).select_from(ReportCaseModel).where(condition)  # type: ignore[arg-type]
                )
            ).scalar_one()
        )

    async def count_same_level_actions(
        self, subject_user_id: UUID, severity: Severity, since: datetime
    ) -> int:
        actions = ModerationActionModel
        reverted = (
            select(actions.reverts_action_id)
            .where(actions.reverts_action_id.is_not(None))
            .scalar_subquery()
        )
        return int(
            (
                await self._session.execute(
                    select(func.count())
                    .select_from(actions)
                    .where(
                        actions.subject_user_id == subject_user_id,
                        actions.actor_kind == "staff",
                        actions.severity == severity.value,
                        actions.created_at >= since,
                        actions.action_type.in_([item.value for item in SANCTION_ACTIONS]),
                        actions.id.not_in(reverted),
                    )
                )
            ).scalar_one()
        )

    async def lock_case(self, case_id: UUID) -> AdminCaseState | None:
        model = (
            await self._session.execute(
                select(ReportCaseModel).where(ReportCaseModel.id == case_id).with_for_update()
            )
        ).scalar_one_or_none()
        if model is None:
            return None
        return AdminCaseState(
            id=model.id,
            case_number=model.case_number,
            kind=CaseKind(model.kind),
            status=CaseStatus(model.status),
            severity=None if model.severity is None else Severity(model.severity),
            triaged_at=model.triaged_at,
            group_id=model.group_id,
            created_at=model.created_at,
            due_at=model.due_at,
            appeal_until=model.appeal_until,
            reply_text=model.reply_text,
            target_type=TargetType(model.target_type),
            target_id=model.target_id,
            target_owner_user_id=model.target_owner_user_id,
            review_round=model.review_round,
            reporter_user_id=model.reporter_user_id,
            reporter_email=model.reporter_email,
            outcome=None if model.outcome is None else CaseOutcome(model.outcome),
            replied_by_staff_id=model.replied_by_staff_id,
            appeal_subject_type=(
                None
                if model.appeal_subject_type is None
                else AppealSubjectType(model.appeal_subject_type)
            ),
            appeal_of_case_id=model.appeal_of_case_id,
            appeal_of_action_id=model.appeal_of_action_id,
            appeal_of_automated_decision_id=model.appeal_of_automated_decision_id,
        )

    async def mark_decided(self, case_id: UUID, staff_id: UUID, now: datetime) -> None:
        await self._session.execute(
            update(ReportCaseModel)
            .where(ReportCaseModel.id == case_id)
            .values(status=CaseStatus.DECIDED.value, decided_at=now, updated_at=now)
        )
        self._add_history(case_id, [CaseStatus.DECIDED], staff_id, now)
        await self._session.flush()

    async def get_group_id(self, case_id: UUID) -> UUID | None:
        return (
            await self._session.execute(
                select(ReportCaseModel.group_id).where(ReportCaseModel.id == case_id)
            )
        ).scalar_one_or_none()

    async def apply_triage(
        self,
        case_id: UUID,
        *,
        severity: Severity,
        target_due_at: datetime | None,
        moves_to_triaged: bool,
        staff_id: UUID,
        now: datetime,
    ) -> None:
        values: dict[str, object] = {
            "severity": severity.value,
            "triaged_at": now,
            "updated_at": now,
        }
        if target_due_at is not None:
            values["target_due_at"] = target_due_at
        if moves_to_triaged:
            values["status"] = CaseStatus.TRIAGED.value
        await self._session.execute(
            update(ReportCaseModel).where(ReportCaseModel.id == case_id).values(**values)
        )
        if moves_to_triaged:
            self._session.add(
                ReportCaseStatusHistoryModel(
                    id=uuid4(),
                    case_id=case_id,
                    status=CaseStatus.TRIAGED.value,
                    occurred_at=now,
                    actor_staff_id=staff_id,
                )
            )
        await self._session.flush()

    async def open_member_case_ids(self, group_id: UUID) -> Sequence[UUID]:
        rows = await self._session.execute(
            select(ReportCaseModel.id)
            .where(
                ReportCaseModel.group_id == group_id,
                ReportCaseModel.status != CaseStatus.CLOSED.value,
            )
            .order_by(ReportCaseModel.id)
            .with_for_update()
        )
        return list(rows.scalars())

    async def has_decision_action(self, case_id: UUID, group_id: UUID | None) -> bool:
        action = ModerationActionModel
        owner = (
            action.case_id == case_id
            if group_id is None
            else or_(action.case_id == case_id, action.group_id == group_id)
        )
        return bool(
            (
                await self._session.execute(
                    select(exists().where(owner, action.action_type != ActionType.RESTORE.value))
                )
            ).scalar_one()
        )

    async def apply_reply(
        self,
        case_id: UUID,
        *,
        outcome: CaseOutcome,
        reply_text: str,
        template_id: UUID,
        is_bad_faith: bool,
        appeal_until: datetime,
        moves_to_decided: bool,
        staff_id: UUID,
        now: datetime,
    ) -> None:
        values: dict[str, object] = {
            "status": CaseStatus.ANSWERED.value,
            "outcome": outcome.value,
            "reply_text": reply_text,
            "reply_template_id": template_id,
            "replied_at": now,
            "replied_by_staff_id": staff_id,
            "appeal_until": appeal_until,
            "is_bad_faith": is_bad_faith,
            "updated_at": now,
        }
        if moves_to_decided:
            values["decided_at"] = now
        await self._session.execute(
            update(ReportCaseModel).where(ReportCaseModel.id == case_id).values(**values)
        )
        statuses = [CaseStatus.DECIDED] if moves_to_decided else []
        self._add_history(case_id, [*statuses, CaseStatus.ANSWERED], staff_id, now)
        await self._session.flush()

    async def apply_appeal_decision(
        self,
        case_id: UUID,
        *,
        appeal_outcome: AppealOutcome,
        reply_text: str,
        template_id: UUID,
        moves_to_decided: bool,
        staff_id: UUID,
        now: datetime,
    ) -> None:
        values: dict[str, object] = {
            "appeal_outcome": appeal_outcome.value,
            "reply_text": reply_text,
            "reply_template_id": template_id,
            "replied_at": now,
            "replied_by_staff_id": staff_id,
            "updated_at": now,
        }
        if moves_to_decided:
            values.update(status=CaseStatus.DECIDED.value, decided_at=now)
        await self._session.execute(
            update(ReportCaseModel).where(ReportCaseModel.id == case_id).values(**values)
        )
        if moves_to_decided:
            self._add_history(case_id, [CaseStatus.DECIDED], staff_id, now)
        await self._session.flush()

    async def refresh_group_due(self, group_id: UUID) -> None:
        nearest = (
            await self._session.execute(
                select(func.min(ReportCaseModel.due_at)).where(
                    ReportCaseModel.group_id == group_id,
                    ReportCaseModel.status.in_(
                        [
                            CaseStatus.RECEIVED.value,
                            CaseStatus.TRIAGED.value,
                            CaseStatus.DECIDED.value,
                        ]
                    ),
                )
            )
        ).scalar_one_or_none()
        if nearest is None:
            return
        await self._session.execute(
            update(ReportCaseGroupModel)
            .where(ReportCaseGroupModel.id == group_id)
            .values(nearest_due_at=nearest)
        )
        await self._session.flush()

    def _add_history(
        self, case_id: UUID, statuses: Sequence[CaseStatus], staff_id: UUID, now: datetime
    ) -> None:
        # uuid7 ids keep `decided` before `answered` in the timeline, which orders by
        # (occurred_at, id) and both rows share one clock reading.
        for status in statuses:
            self._session.add(
                ReportCaseStatusHistoryModel(
                    id=uuid7(),
                    case_id=case_id,
                    status=status.value,
                    occurred_at=now,
                    actor_staff_id=staff_id,
                )
            )

    async def set_assignee(self, case_ids: Sequence[UUID], assignee_staff_id: UUID | None) -> None:
        await self._session.execute(
            update(ReportCaseModel)
            .where(ReportCaseModel.id.in_(list(case_ids)))
            .values(assignee_staff_id=assignee_staff_id)
        )
        await self._session.flush()

    async def add_police_report(
        self,
        case_id: UUID,
        *,
        police_report_ref: str,
        reported_at: datetime,
        note: str | None,
        staff_id: UUID,
        now: datetime,
    ) -> AdminPoliceReportRecord:
        model = ReportCasePoliceReportModel(
            id=uuid4(),
            case_id=case_id,
            police_report_ref=police_report_ref,
            reported_at=reported_at,
            note=note,
            recorded_by=staff_id,
            recorded_at=now,
        )
        self._session.add(model)
        await self._session.flush()
        return _police_record(model)


def _police_record(model: ReportCasePoliceReportModel) -> AdminPoliceReportRecord:
    return AdminPoliceReportRecord(
        id=model.id,
        case_id=model.case_id,
        police_report_ref=model.police_report_ref,
        reported_at=model.reported_at,
        note=model.note,
        recorded_by=model.recorded_by,
        recorded_at=model.recorded_at,
    )
