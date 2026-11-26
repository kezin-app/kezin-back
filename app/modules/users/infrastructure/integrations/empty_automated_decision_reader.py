"""INTERIM (epic 3): stands in for reports `AutomatedDecisionReader` until the reports epic.

No automated decision exists yet.
"""

from uuid import UUID

from app.common.contracts.automated_decisions import AutomatedDecisionInfo


class EmptyAutomatedDecisionReader:
    """INTERIM (epic 3): stands in for reports `AutomatedDecisionReader` until the reports
    epic."""

    async def get_active_decision(
        self, user_id: UUID, decision_type: str, language: str
    ) -> AutomatedDecisionInfo | None:
        return None
