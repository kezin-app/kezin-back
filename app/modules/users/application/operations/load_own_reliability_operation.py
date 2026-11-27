from typing import Final
from uuid import UUID

from app.common.contracts.automated_decisions import AutomatedDecisionReader
from app.common.contracts.reliability import ReliabilityReader
from app.common.exceptions.base import InvalidDependencyStateError
from app.modules.users.application.dto import ReliabilityDto
from app.modules.users.application.mappers.profile_mapper import reliability

RELIABILITY_DECISION_TYPE: Final = "approval_only_joining"


async def load_own_reliability(
    user_id: UUID,
    language: str,
    reliabilities: ReliabilityReader,
    decisions: AutomatedDecisionReader,
) -> ReliabilityDto:
    """The owner's reliability card (BRQ-02 S3, R4, R5): the figures from participations and,
    while a restriction applies, its localized reason and appeal state from the reports
    automated decision. A restriction without an active decision is a dependency state error
    (503)."""
    own = await reliabilities.get_own_reliability(user_id)
    if own.restriction is None:
        return reliability(own, None)
    decision = await decisions.get_active_decision(user_id, RELIABILITY_DECISION_TYPE, language)
    if decision is None:
        raise InvalidDependencyStateError("reports")
    return reliability(own, decision)
