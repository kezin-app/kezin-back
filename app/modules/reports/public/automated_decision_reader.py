"""`AutomatedDecisionReader`: users reads the restriction reason and appeal state of the own
profile (reports.md §5.1; BRQ-02 S3.3-S3.4, R5)."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.automated_decisions import AutomatedDecisionInfo
from app.common.localization.service import normalize_locale, reset_locale, set_locale
from app.modules.reports.application.mappers.automated_decision_mapper import (
    decision_reason_text,
)
from app.modules.reports.domain.entities import AutomatedDecisionRecord
from app.modules.reports.domain.enums import AppealOutcome, CaseStatus
from app.modules.reports.domain.interfaces.repositories import AutomatedDecisionRepository


def _appeal_status(decision: AutomatedDecisionRecord) -> str:
    if decision.appeal_case_id is None:
        return "none"
    if decision.appeal_case_status is not CaseStatus.CLOSED:
        return "open"
    if decision.appeal_outcome is AppealOutcome.UPHELD:
        return "upheld"
    if decision.appeal_outcome is AppealOutcome.REJECTED:
        return "rejected"
    return "none"


class ReportsAutomatedDecisionReader:
    def __init__(
        self,
        session: AsyncSession,
        decisions_for: Callable[[AsyncSession], AutomatedDecisionRepository],
    ) -> None:
        self._decisions = decisions_for(session)

    async def get_active_decision(
        self, user_id: UUID, decision_type: str, language: str
    ) -> AutomatedDecisionInfo | None:
        decision = await self._decisions.get_active(user_id, decision_type)
        if decision is None:
            return None
        token = set_locale(normalize_locale(language))
        try:
            reason_text = decision_reason_text(decision)
        finally:
            reset_locale(token)
        return AutomatedDecisionInfo(
            decision_id=decision.id,
            decision_type=decision.decision_type.value,
            reason_text=reason_text,
            appeal_status=_appeal_status(decision),  # type: ignore[arg-type]
            appeal_case_id=decision.appeal_case_id,
        )
