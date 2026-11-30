"""Automated decision ports. Owner: reports.

`AutomatedDecisionReader` (consumer: users, own profile restriction) and
`AutomatedDecisionService` (consumer: participations, reliability restriction record and
metric recovery). Until the reports epic binds the real reader, users keeps an interim adapter
with no active decision.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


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


class AutomatedDecisionNotActive(Exception):
    """The decision was already lifted or expired: the caller ignores it."""


class AutomatedDecisionService(Protocol):
    """Writing port: uses the caller's `AsyncSession` and never commits.

    Reports alone decides when a restriction ends and with which `LiftReason` (AD-17).
    Raises `AutomatedDecisionNotActive`. Emits `reports.automated_decision.applied` and
    `reports.automated_decision.lifted` in the caller's transaction.
    """

    async def record_applied(
        self,
        session: AsyncSession,
        user_id: UUID,
        decision_type: Literal["approval_only_joining"],
        subject_type: Literal["event"],
        subject_id: UUID,
        metric_name: Literal["attendance_last_10_confirmed"],
        metric_value: int,
        threshold: int,
        applied_at: datetime,
    ) -> UUID: ...  # reports sets ends_at itself; returns decision_id

    async def report_metric_recovered(
        self, session: AsyncSession, decision_id: UUID, metric_value: int, at: datetime
    ) -> None: ...  # lifts the decision with LiftReason metric_recovered
