from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.modules.reports.domain.entities import (
    AdminActionRecord,
    InvitationCooldownRecord,
    InvitationFileReportRecord,
    InvitationFileState,
)
from app.modules.reports.domain.enums import (
    ActionType,
    AutomatedDecisionType,
    CaseStatus,
    GroupDecision,
    GroupKind,
    GroupStatus,
    RestrictionKind,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_admin_action_repository import (
    admin_action_record,
    admin_action_select,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    AutomatedDecisionModel,
    ModerationActionModel,
    ReportCaseGroupModel,
    ReportCaseModel,
)

G = ReportCaseGroupModel
NOT_RESTRICTIONS = (
    ActionType.RESTORE.value,
    ActionType.LIFT_AUTOMATED_DECISION.value,
    ActionType.APPROVE_EVENT.value,
)


class SqlAlchemyInvitationFileRepository:
    """Invitation-report files (`report_case_group` of kind `invitation_sender`) in the caller's
    transaction; it never commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_file(self, group_id: UUID) -> InvitationFileState | None:
        return _state(
            (await self._session.execute(select(G).where(*_file_of(group_id)))).scalar_one_or_none()
        )

    async def lock_file(self, group_id: UUID) -> InvitationFileState | None:
        return _state(
            (
                await self._session.execute(select(G).where(*_file_of(group_id)).with_for_update())
            ).scalar_one_or_none()
        )

    async def list_reports(self, group_id: UUID) -> Sequence[InvitationFileReportRecord]:
        rows = await self._session.execute(
            select(ReportCaseModel)
            .where(ReportCaseModel.group_id == group_id)
            .order_by(ReportCaseModel.created_at, ReportCaseModel.id)
        )
        reports = []
        for model in rows.scalars():
            if model.target_id is None:
                continue
            reports.append(
                InvitationFileReportRecord(
                    case_id=model.id,
                    case_number=model.case_number,
                    reporter_user_id=model.reporter_user_id,
                    invitation_id=model.target_id,
                    created_at=model.created_at,
                    due_at=model.due_at,
                    status=CaseStatus(model.status),
                )
            )
        return reports

    async def list_cooldowns(self, sender_user_id: UUID) -> Sequence[InvitationCooldownRecord]:
        decision = AutomatedDecisionModel
        automated = (
            await self._session.execute(
                select(decision).where(
                    decision.user_id == sender_user_id,
                    decision.decision_type == AutomatedDecisionType.INVITATION_COOLDOWN.value,
                )
            )
        ).scalars()
        action = ModerationActionModel
        restore = aliased(ModerationActionModel)
        moderator = (
            await self._session.execute(
                select(action, restore.created_at)
                .outerjoin(
                    restore,
                    and_(
                        restore.reverts_action_id == action.id,
                        restore.action_type == ActionType.RESTORE.value,
                    ),
                )
                .where(
                    action.subject_user_id == sender_user_id,
                    action.action_type == ActionType.RESTRICT.value,
                    action.restriction_kind == RestrictionKind.INVITATION_COOLDOWN.value,
                    action.rejected_at.is_(None),
                )
            )
        ).all()
        cooldowns = [
            InvitationCooldownRecord(
                id=model.id,
                source="automated",
                applied_at=model.applied_at,
                ends_at=model.ends_at,
                ended_at=model.lifted_at,
            )
            for model in automated
        ] + [
            InvitationCooldownRecord(
                id=row[0].id,
                source="moderator",
                applied_at=row[0].starts_at,
                ends_at=row[0].ends_at,
                ended_at=row[1],
            )
            for row in moderator
        ]
        return sorted(cooldowns, key=lambda item: (item.applied_at, item.id), reverse=True)

    async def list_restrictions(
        self, sender_user_id: UUID, limit: int
    ) -> Sequence[AdminActionRecord]:
        model = ModerationActionModel
        rows = await self._session.execute(
            admin_action_select()
            .where(
                model.subject_user_id == sender_user_id,
                model.action_type.not_in(NOT_RESTRICTIONS),
            )
            .order_by(model.created_at.desc(), model.id)
            .limit(limit)
        )
        return [admin_action_record(row[0], row[1]) for row in rows.all()]

    async def mark_replied(self, group_id: UUID, decision: GroupDecision, at: datetime) -> None:
        await self._session.execute(
            update(G)
            .where(G.id == group_id)
            .values(status=GroupStatus.REPLIED.value, decision=decision.value, decided_at=at)
        )
        await self._session.flush()


def _file_of(group_id: UUID) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    return G.id == group_id, G.kind == GroupKind.INVITATION_SENDER.value


def _state(model: ReportCaseGroupModel | None) -> InvitationFileState | None:
    if model is None or model.subject_user_id is None:
        return None
    return InvitationFileState(
        id=model.id,
        sender_user_id=model.subject_user_id,
        status=GroupStatus(model.status),
        decision=None if model.decision is None else GroupDecision(model.decision),
        opened_at=model.opened_at,
        decided_at=model.decided_at,
        closed_at=model.closed_at,
        nearest_due_at=model.nearest_due_at,
    )
