"""Event subscribers participations declares (`participations.md` §6.2). The composition root
builds them and lists them in `build_subscribers()`. Delivery is deduplicated by the platform
inbox."""

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts import reports_events
from app.common.contracts.attendances_events import (
    EVENT_EVALUATED,
    EVENT_EVALUATED_VERSION,
    RECORDING_CORRECTED,
    RECORDING_CORRECTED_VERSION,
)
from app.common.contracts.blocks_events import BLOCK_CREATED, BLOCK_CREATED_VERSION
from app.common.contracts.events_events import (
    EVENT_CANCELLED,
    EVENT_CANCELLED_VERSION,
    EVENT_CHANGED,
    EVENT_CHANGED_VERSION,
)
from app.common.contracts.users_events import (
    USER_DELETION_REQUESTED,
    USER_DELETION_REQUESTED_VERSION,
    USER_STATUS_CHANGED,
    USER_STATUS_CHANGED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.participations.application.use_cases.close_cancelled_event import (
    CloseCancelledEventUseCase,
)
from app.modules.participations.application.use_cases.project_restriction import (
    ProjectRestrictionUseCase,
)
from app.modules.participations.application.use_cases.record_reliability_samples import (
    RecordReliabilitySamplesUseCase,
)
from app.modules.participations.application.use_cases.reset_confirmations import (
    ResetConfirmationsUseCase,
)
from app.modules.participations.application.use_cases.withdraw_user import WithdrawUserUseCase
from app.modules.participations.domain.enums import EndReason, LiftReason, RestrictionSource
from app.modules.participations.domain.interfaces.repositories import (
    ParticipationRepository,
    ReliabilityRepository,
)

logger = logging.getLogger(__name__)

RESET_CONFIRMATIONS_SUBSCRIBER: Final = "participations.reset_confirmations_on_changed"
CLOSE_ON_CANCELLED_SUBSCRIBER: Final = "participations.close_on_cancelled"
WITHDRAW_BANNED_SUBSCRIBER: Final = "participations.withdraw_banned_user"
SAMPLES_ON_EVALUATED_SUBSCRIBER: Final = "participations.reliability_samples_on_evaluated"
SAMPLES_ON_CORRECTED_SUBSCRIBER: Final = "participations.reliability_samples_on_corrected"
WITHDRAW_DELETED_SUBSCRIBER: Final = "participations.withdraw_deleted_user"
WITHDRAW_BLOCKED_SUBSCRIBER: Final = "participations.withdraw_blocked_user"
RESTRICTION_AUTOMATED_APPLIED_SUBSCRIBER: Final = (
    "participations.restriction_on_automated_decision_applied"
)
RESTRICTION_AUTOMATED_LIFTED_SUBSCRIBER: Final = (
    "participations.restriction_on_automated_decision_lifted"
)
RESTRICTION_ACTION_APPLIED_SUBSCRIBER: Final = (
    "participations.restriction_on_moderation_action_applied"
)
RESTRICTION_ACTION_REVERTED_SUBSCRIBER: Final = (
    "participations.restriction_on_moderation_action_reverted"
)
RESTRICTION_ACTION_ENDED_SUBSCRIBER: Final = "participations.restriction_on_moderation_action_ended"
_BANNED: Final = "banned"
_APPROVAL_ONLY_JOINING: Final = "approval_only_joining"
# Reason of an automated row: reports records it only for the reliability metric (BRQ-02 S3).
_AUTOMATED_REASON: Final = "reliability_below_threshold"
_MODERATOR_REASON: Final = "moderator_restriction"


class _ResetConfirmationsSubscriber(Subscriber):
    """`events.event.changed` with `schedule_or_place_changed` → reset confirmations."""

    name = RESET_CONFIRMATIONS_SUBSCRIBER
    event_name = EVENT_CHANGED
    event_version = EVENT_CHANGED_VERSION

    def __init__(
        self,
        participations_for: Callable[[AsyncSession], ParticipationRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._participations_for = participations_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        if not payload.get("schedule_or_place_changed"):
            return
        reset = await ResetConfirmationsUseCase(
            self._participations_for(session), self._outbox_for(session)
        ).execute(
            UUID(str(payload["event_id"])), datetime.fromisoformat(str(payload["changed_at"]))
        )
        logger.info(
            "participations_confirmations_reset outbox_id=%s count=%s", event.outbox_id, reset
        )


class _CloseOnCancelledSubscriber(Subscriber):
    """`events.event.cancelled` → expire pending requests and close the Waitlist."""

    name = CLOSE_ON_CANCELLED_SUBSCRIBER
    event_name = EVENT_CANCELLED
    event_version = EVENT_CANCELLED_VERSION

    def __init__(
        self,
        participations_for: Callable[[AsyncSession], ParticipationRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._participations_for = participations_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await CloseCancelledEventUseCase(
            self._participations_for(session), self._outbox_for(session)
        ).execute(
            UUID(str(payload["event_id"])), datetime.fromisoformat(str(payload["cancelled_at"]))
        )


def event_terms_subscribers(
    participations_for: Callable[[AsyncSession], ParticipationRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> tuple[Subscriber, ...]:
    return (
        _ResetConfirmationsSubscriber(participations_for, outbox_for),
        _CloseOnCancelledSubscriber(participations_for, outbox_for),
    )


class _WithdrawSubscriber(Subscriber):
    def __init__(
        self,
        participations_for: Callable[[AsyncSession], ParticipationRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._participations_for = participations_for
        self._outbox_for = outbox_for

    async def _withdraw(
        self,
        event: EventEnvelope,
        session: AsyncSession,
        user_id: UUID,
        end_reason: EndReason,
        organizer_id: UUID | None = None,
    ) -> None:
        withdrawn = await WithdrawUserUseCase(
            self._participations_for(session), self._outbox_for(session)
        ).execute(user_id, end_reason, organizer_id=organizer_id)
        logger.info(
            "participations_user_withdrawn outbox_id=%s end_reason=%s events=%s",
            event.outbox_id,
            end_reason.value,
            withdrawn,
        )


class _WithdrawBannedSubscriber(_WithdrawSubscriber):
    """`users.user.status_changed` → banned: going participations end (removed_by_moderation),
    requests are cancelled, waiting entries left. Suspended keeps everything
    (Q-PARTICIPATIONS-11)."""

    name = WITHDRAW_BANNED_SUBSCRIBER
    event_name = USER_STATUS_CHANGED
    event_version = USER_STATUS_CHANGED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        if event.payload.get("status") != _BANNED:
            return
        await self._withdraw(
            event, session, UUID(str(event.payload["user_id"])), EndReason.REMOVED_BY_MODERATION
        )


class _WithdrawDeletedSubscriber(_WithdrawSubscriber):
    """`users.user.deletion_requested` → going participations end (account_closed), requests
    are cancelled, waiting entries left (D-15)."""

    name = WITHDRAW_DELETED_SUBSCRIBER
    event_name = USER_DELETION_REQUESTED
    event_version = USER_DELETION_REQUESTED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await self._withdraw(
            event, session, UUID(str(event.payload["user_id"])), EndReason.ACCOUNT_CLOSED
        )


class _WithdrawBlockedSubscriber(_WithdrawSubscriber):
    """`blocks.block.created` → the blocked user leaves the blocker's events that have not
    started (end_reason blocked); an event in progress keeps them (BRQ-11 A9)."""

    name = WITHDRAW_BLOCKED_SUBSCRIBER
    event_name = BLOCK_CREATED
    event_version = BLOCK_CREATED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await self._withdraw(
            event,
            session,
            UUID(str(event.payload["blocked_id"])),
            EndReason.BLOCKED,
            organizer_id=UUID(str(event.payload["blocker_id"])),
        )


def account_and_block_subscribers(
    participations_for: Callable[[AsyncSession], ParticipationRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> tuple[Subscriber, ...]:
    return (
        _WithdrawBannedSubscriber(participations_for, outbox_for),
        _WithdrawDeletedSubscriber(participations_for, outbox_for),
        _WithdrawBlockedSubscriber(participations_for, outbox_for),
    )


class _ReliabilitySamplesSubscriber(Subscriber):
    """An attendances evaluation → reliability samples and recalculation requests (BRQ-02 S3
    step 1). `at_field` names the payload's own time field."""

    at_field: str

    def __init__(
        self,
        reliability_for: Callable[[AsyncSession], ReliabilityRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._reliability_for = reliability_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        sampled = await RecordReliabilitySamplesUseCase(
            self._reliability_for(session), self._outbox_for(session)
        ).execute(
            UUID(str(payload["event_id"])),
            datetime.fromisoformat(str(payload["start_at"])),
            str(payload["recording_status"]),
            [UUID(str(user_id)) for user_id in payload["participant_user_ids"]],
            datetime.fromisoformat(str(payload[self.at_field])),
        )
        logger.info(
            "participations_reliability_sampled outbox_id=%s samples=%s", event.outbox_id, sampled
        )


class _SamplesOnEvaluatedSubscriber(_ReliabilitySamplesSubscriber):
    name = SAMPLES_ON_EVALUATED_SUBSCRIBER
    event_name = EVENT_EVALUATED
    event_version = EVENT_EVALUATED_VERSION
    at_field = "evaluated_at"


class _SamplesOnCorrectedSubscriber(_ReliabilitySamplesSubscriber):
    """A staff correction after the window rewrites the samples (BRQ-13 S7 step 4)."""

    name = SAMPLES_ON_CORRECTED_SUBSCRIBER
    event_name = RECORDING_CORRECTED
    event_version = RECORDING_CORRECTED_VERSION
    at_field = "corrected_at"


def reliability_subscribers(
    reliability_for: Callable[[AsyncSession], ReliabilityRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> tuple[Subscriber, ...]:
    return (
        _SamplesOnEvaluatedSubscriber(reliability_for, outbox_for),
        _SamplesOnCorrectedSubscriber(reliability_for, outbox_for),
    )


ReliabilityFor = Callable[[AsyncSession], ReliabilityRepository]
OutboxFor = Callable[[AsyncSession], EventOutbox]


def _time(value: object) -> datetime:
    return datetime.fromisoformat(str(value))


def _optional_time(value: object) -> datetime | None:
    return None if value is None else _time(value)


def _uuid(value: object) -> UUID:
    return UUID(str(value))


class _RestrictionSubscriber(Subscriber):
    """Base of the five reports reactions of the approval-only projection (AD-17)."""

    def __init__(self, reliability_for: ReliabilityFor, outbox_for: OutboxFor) -> None:
        self._reliability_for = reliability_for
        self._outbox_for = outbox_for

    def _projection(self, session: AsyncSession) -> ProjectRestrictionUseCase:
        return ProjectRestrictionUseCase(self._reliability_for(session), self._outbox_for(session))


class _AutomatedDecisionAppliedSubscriber(_RestrictionSubscriber):
    """`reports.automated_decision.applied` approval_only_joining → automated row keyed by the
    decision (BRQ-02 S3 step 2)."""

    name = RESTRICTION_AUTOMATED_APPLIED_SUBSCRIBER
    event_name = reports_events.AUTOMATED_DECISION_APPLIED
    event_version = reports_events.AUTOMATED_DECISION_APPLIED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if p.get("decision_type") != _APPROVAL_ONLY_JOINING:
            return
        metric = p.get("metric_value")
        await self._projection(session).apply(
            user_id=_uuid(p["user_id"]),
            source=RestrictionSource.AUTOMATED,
            decision_id=_uuid(p["automated_decision_id"]),
            reason_code=_AUTOMATED_REASON,
            metric_percent=int(metric)
            if p.get("unit") == "percent" and metric is not None
            else None,
            applied_at=_time(p["applied_at"]),
            ends_at=_optional_time(p.get("ends_at")),
            case_id=None,
        )


class _AutomatedDecisionLiftedSubscriber(_RestrictionSubscriber):
    """`reports.automated_decision.lifted` → end the row at once, whatever the reason (BRQ-11
    AC9, A10; BRQ-02 S3 step 5)."""

    name = RESTRICTION_AUTOMATED_LIFTED_SUBSCRIBER
    event_name = reports_events.AUTOMATED_DECISION_LIFTED
    event_version = reports_events.AUTOMATED_DECISION_LIFTED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if p.get("decision_type") != _APPROVAL_ONLY_JOINING:
            return
        await self._projection(session).lift(
            decision_id=_uuid(p["automated_decision_id"]),
            lift_reason=LiftReason(str(p["lift_reason"])),
            lifted_at=_time(p["lifted_at"]),
        )


class _ModerationActionAppliedSubscriber(_RestrictionSubscriber):
    """`reports.moderation_action.applied` restrict with restriction_kind approval_only_joining
    → moderator row keyed by the action id (BRQ-13 S2)."""

    name = RESTRICTION_ACTION_APPLIED_SUBSCRIBER
    event_name = reports_events.MODERATION_ACTION_APPLIED
    event_version = reports_events.MODERATION_ACTION_APPLIED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if (
            p.get("action_type") != "restrict"
            or p.get("restriction_kind") != _APPROVAL_ONLY_JOINING
            or p.get("subject_user_id") is None
        ):
            return
        await self._projection(session).apply(
            user_id=_uuid(p["subject_user_id"]),
            source=RestrictionSource.MODERATOR,
            decision_id=_uuid(p["action_id"]),
            reason_code=str(p.get("rule_code") or _MODERATOR_REASON),
            metric_percent=None,
            applied_at=_time(p.get("starts_at") or p["occurred_at"]),
            ends_at=_optional_time(p.get("ends_at")),
            case_id=None if p.get("case_id") is None else _uuid(p["case_id"]),
        )


class _ModerationActionRevertedSubscriber(_RestrictionSubscriber):
    """`reports.moderation_action.reverted` → end the row of `reverted_action_id`."""

    name = RESTRICTION_ACTION_REVERTED_SUBSCRIBER
    event_name = reports_events.MODERATION_ACTION_REVERTED
    event_version = reports_events.MODERATION_ACTION_REVERTED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if p.get("restriction_kind") != _APPROVAL_ONLY_JOINING:
            return
        await self._projection(session).lift(
            decision_id=_uuid(p["reverted_action_id"]),
            lift_reason=LiftReason(str(p["lift_reason"])),
            lifted_at=_time(p["occurred_at"]),
        )


class _ModerationActionEndedSubscriber(_RestrictionSubscriber):
    """`reports.moderation_action.ended` → end the row of `action_id` (lift_reason expired)."""

    name = RESTRICTION_ACTION_ENDED_SUBSCRIBER
    event_name = reports_events.MODERATION_ACTION_ENDED
    event_version = reports_events.MODERATION_ACTION_ENDED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if p.get("restriction_kind") != _APPROVAL_ONLY_JOINING:
            return
        await self._projection(session).lift(
            decision_id=_uuid(p["action_id"]),
            lift_reason=LiftReason(str(p.get("lift_reason") or LiftReason.EXPIRED.value)),
            lifted_at=_time(p["ended_at"]),
        )


def restriction_projection_subscribers(
    reliability_for: ReliabilityFor, outbox_for: OutboxFor
) -> tuple[Subscriber, ...]:
    return (
        _AutomatedDecisionAppliedSubscriber(reliability_for, outbox_for),
        _AutomatedDecisionLiftedSubscriber(reliability_for, outbox_for),
        _ModerationActionAppliedSubscriber(reliability_for, outbox_for),
        _ModerationActionRevertedSubscriber(reliability_for, outbox_for),
        _ModerationActionEndedSubscriber(reliability_for, outbox_for),
    )
