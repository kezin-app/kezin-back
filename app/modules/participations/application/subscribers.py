"""Event subscribers participations declares (`participations.md` §6.2). The composition root
builds them and lists them in `build_subscribers()`. Delivery is deduplicated by the platform
inbox."""

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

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
from app.modules.participations.application.use_cases.record_reliability_samples import (
    RecordReliabilitySamplesUseCase,
)
from app.modules.participations.application.use_cases.reset_confirmations import (
    ResetConfirmationsUseCase,
)
from app.modules.participations.application.use_cases.withdraw_user import WithdrawUserUseCase
from app.modules.participations.domain.enums import EndReason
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
_BANNED: Final = "banned"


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
