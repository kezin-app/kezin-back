from uuid import UUID

from app.common.localization.service import translate
from app.modules.reports.application.dto import AutomatedDecisionDto, CaseTargetDto
from app.modules.reports.application.mappers.automated_decision_mapper import (
    decision_explanation,
    decision_how_to_lift,
    decision_metric,
    decision_title,
)
from app.modules.reports.domain.enums import (
    AutomatedDecisionStatus,
    AutomatedDecisionType,
    TargetType,
)
from app.modules.reports.domain.exceptions import ReportAutomatedDecisionNotFoundError
from app.modules.reports.domain.interfaces.repositories import AutomatedDecisionRepository
from app.modules.reports.domain.rules.reporter_view import reporter_visible_status


class GetAutomatedDecisionUseCase:
    """`reports_get_automated_decision` (reports.yaml; BRQ-11 S4 step 1, R7, A10, AC8; BRQ-02 S3
    steps 2-5, R5, AC5; BRQ-07 A6, AC8).

    Read only; allowed in a restricted session. Only the affected user can read it. The notice
    states what changed, the metric against its threshold, how the measure is lifted and, while
    it is applied with no appeal filed, that the user can object. Protected attributes are never
    inputs and never shown.
    """

    def __init__(self, decisions: AutomatedDecisionRepository) -> None:
        self._decisions = decisions

    async def execute(self, user_id: UUID, decision_id: UUID) -> AutomatedDecisionDto:
        decision = await self._decisions.get_for_user(user_id, decision_id)
        if decision is None:
            raise ReportAutomatedDecisionNotFoundError
        subject = None
        if decision.decision_type is AutomatedDecisionType.EVENT_AUTO_HIDE and decision.subject_id:
            subject = CaseTargetDto(
                TargetType.EVENT,
                decision.subject_id,
                decision.subject_title or translate("report_target_unknown"),
            )
        return AutomatedDecisionDto(
            automated_decision_id=decision.id,
            decision_type=decision.decision_type.value,
            title=decision_title(decision.decision_type),
            explanation=decision_explanation(decision.decision_type),
            metric=decision_metric(decision),
            how_to_lift=decision_how_to_lift(decision),
            subject=subject,
            applied_at=decision.applied_at,
            ends_at=decision.ends_at,
            status=decision.status.value,
            lifted_at=decision.lifted_at,
            lift_reason=decision.lift_reason,
            can_appeal=(
                decision.status is AutomatedDecisionStatus.APPLIED
                and decision.appeal_case_id is None
            ),
            appeal_case_id=decision.appeal_case_id,
            appeal_status=(
                None
                if decision.appeal_case_status is None
                else reporter_visible_status(decision.appeal_case_status)
            ),
            appeal_outcome=decision.appeal_outcome,
        )
