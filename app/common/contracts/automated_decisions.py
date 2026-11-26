"""Automated decision reader. Owner: reports. Consumer: users (own profile restriction).

Holds only the reader users needs; `AutomatedDecisionService` arrives with the reports epic.
Until then users binds the reader to an interim adapter with no active decision.
"""

from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID


@dataclass(frozen=True)
class AutomatedDecisionInfo:
    decision_id: UUID
    decision_type: str
    reason_text: str  # localized
    appeal_status: Literal["none", "open", "upheld", "rejected"]
    appeal_case_id: UUID | None


class AutomatedDecisionReader(Protocol):
    async def get_active_decision(
        self, user_id: UUID, decision_type: str, language: str
    ) -> AutomatedDecisionInfo | None: ...
