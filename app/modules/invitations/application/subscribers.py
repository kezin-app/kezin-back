"""Event subscribers invitations declares (`invitations.md` §6.2). The composition root builds
them and lists them in `build_subscribers()`. Delivery is deduplicated by the platform inbox."""

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts import blocks_events, reports_events, users_events
from app.common.contracts.events_events import (
    EVENT_CANCELLED,
    EVENT_CANCELLED_VERSION,
    EVENT_CHANGED,
    EVENT_CHANGED_VERSION,
    EVENT_PUBLISHED,
    EVENT_PUBLISHED_VERSION,
)
from app.common.contracts.participations_events import (
    PARTICIPATION_JOINED,
    PARTICIPATION_JOINED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.invitations.application.use_cases.accept_invitations_on_join import (
    AcceptInvitationsOnJoinUseCase,
)
from app.modules.invitations.application.use_cases.erase_user_invitations import (
    EraseUserInvitationsUseCase,
)
from app.modules.invitations.application.use_cases.expire_link_on_cancel import (
    ExpireLinkOnCancelUseCase,
)
from app.modules.invitations.application.use_cases.mark_invitation_reported import (
    MarkInvitationReportedUseCase,
)
from app.modules.invitations.application.use_cases.project_sender_cooldown import (
    ProjectSenderCooldownUseCase,
)
from app.modules.invitations.application.use_cases.request_link_expiry import (
    RequestLinkExpiryUseCase,
)
from app.modules.invitations.application.use_cases.withhold_blocked_invitations import (
    WithholdBlockedInvitationsUseCase,
)
from app.modules.invitations.domain.interfaces.repositories import (
    InvitationCooldownRepository,
    InvitationRepository,
    PrivateLinkRepository,
)

logger = logging.getLogger(__name__)

ACCEPT_ON_JOIN_SUBSCRIBER: Final = "invitations.accept_on_join"
REQUEST_EXPIRY_ON_PUBLISHED_SUBSCRIBER: Final = "invitations.request_link_expiry_on_published"
REQUEST_EXPIRY_ON_CHANGED_SUBSCRIBER: Final = "invitations.request_link_expiry_on_changed"
EXPIRE_ON_CANCELLED_SUBSCRIBER: Final = "invitations.expire_link_on_cancelled"
COOLDOWN_AUTOMATED_APPLIED_SUBSCRIBER: Final = "invitations.cooldown_on_automated_decision_applied"
COOLDOWN_AUTOMATED_LIFTED_SUBSCRIBER: Final = "invitations.cooldown_on_automated_decision_lifted"
COOLDOWN_ACTION_APPLIED_SUBSCRIBER: Final = "invitations.cooldown_on_moderation_action_applied"
COOLDOWN_ACTION_REVERTED_SUBSCRIBER: Final = "invitations.cooldown_on_moderation_action_reverted"
COOLDOWN_ACTION_ENDED_SUBSCRIBER: Final = "invitations.cooldown_on_moderation_action_ended"
INVITATION_COOLDOWN: Final = "invitation_cooldown"
MARK_REPORTED_SUBSCRIBER: Final = "invitations.mark_reported_on_case_created"
ERASE_ON_USER_DELETED_SUBSCRIBER: Final = "invitations.erase_on_user_deleted"
ERASE_ON_HOLD_RELEASED_SUBSCRIBER: Final = "invitations.erase_on_legal_hold_released"
WITHHOLD_ON_BLOCK_SUBSCRIBER: Final = "invitations.withhold_on_block_created"


class _AcceptOnJoinSubscriber(Subscriber):
    name = ACCEPT_ON_JOIN_SUBSCRIBER
    event_name = PARTICIPATION_JOINED
    event_version = PARTICIPATION_JOINED_VERSION

    def __init__(self, invitations_for: Callable[[AsyncSession], InvitationRepository]) -> None:
        self._invitations_for = invitations_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        accepted = await AcceptInvitationsOnJoinUseCase(self._invitations_for(session)).execute(
            UUID(str(payload["event_id"])),
            UUID(str(payload["user_id"])),
            datetime.fromisoformat(str(payload["joined_at"])),
        )
        logger.info("invitations_accepted_on_join outbox_id=%s count=%s", event.outbox_id, accepted)


def accept_on_join_subscriber(
    invitations_for: Callable[[AsyncSession], InvitationRepository],
) -> Subscriber:
    return _AcceptOnJoinSubscriber(invitations_for)


def _is_private(payload: object) -> bool:
    return isinstance(payload, dict) and payload.get("type") == "private"


class _RequestExpiryOnPublishedSubscriber(Subscriber):
    """`events.event.published` of a Private Event → request the expiry job at `start_at`. A
    resume carries the same start, so the queueing lock makes it idempotent."""

    name = REQUEST_EXPIRY_ON_PUBLISHED_SUBSCRIBER
    event_name = EVENT_PUBLISHED
    event_version = EVENT_PUBLISHED_VERSION

    def __init__(self, outbox_for: Callable[[AsyncSession], EventOutbox]) -> None:
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        if not _is_private(event.payload):
            return
        await RequestLinkExpiryUseCase(self._outbox_for(session)).execute(
            UUID(str(event.payload["event_id"])),
            datetime.fromisoformat(str(event.payload["start_at"])),
        )


def request_expiry_on_published_subscriber(
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _RequestExpiryOnPublishedSubscriber(outbox_for)


class _RequestExpiryOnChangedSubscriber(Subscriber):
    """`events.event.changed` of a Private Event whose start changed → request the expiry job at
    the new start (the run for the old start is a no-op at fire time)."""

    name = REQUEST_EXPIRY_ON_CHANGED_SUBSCRIBER
    event_name = EVENT_CHANGED
    event_version = EVENT_CHANGED_VERSION

    def __init__(self, outbox_for: Callable[[AsyncSession], EventOutbox]) -> None:
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        new = payload.get("new")
        if not _is_private(payload) or "start_at" not in payload.get("changed_fields", []):
            return
        if not isinstance(new, dict) or "start_at" not in new:
            return
        await RequestLinkExpiryUseCase(self._outbox_for(session)).execute(
            UUID(str(payload["event_id"])), datetime.fromisoformat(str(new["start_at"]))
        )


def request_expiry_on_changed_subscriber(
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _RequestExpiryOnChangedSubscriber(outbox_for)


class _ExpireOnCancelledSubscriber(Subscriber):
    name = EXPIRE_ON_CANCELLED_SUBSCRIBER
    event_name = EVENT_CANCELLED
    event_version = EVENT_CANCELLED_VERSION

    def __init__(self, links_for: Callable[[AsyncSession], PrivateLinkRepository]) -> None:
        self._links_for = links_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await ExpireLinkOnCancelUseCase(self._links_for(session)).execute(
            UUID(str(payload["event_id"])), datetime.fromisoformat(str(payload["cancelled_at"]))
        )


def expire_on_cancelled_subscriber(
    links_for: Callable[[AsyncSession], PrivateLinkRepository],
) -> Subscriber:
    return _ExpireOnCancelledSubscriber(links_for)


CooldownsFor = Callable[[AsyncSession], InvitationCooldownRepository]
OutboxFor = Callable[[AsyncSession], EventOutbox]


class _CooldownSubscriber(Subscriber):
    """Base of the five reports reactions: it builds the projection use case on the session."""

    def __init__(self, cooldowns_for: CooldownsFor, outbox_for: OutboxFor) -> None:
        self._cooldowns_for = cooldowns_for
        self._outbox_for = outbox_for

    def _projection(self, session: AsyncSession) -> ProjectSenderCooldownUseCase:
        return ProjectSenderCooldownUseCase(self._cooldowns_for(session), self._outbox_for(session))


def _time(value: object) -> datetime:
    return datetime.fromisoformat(str(value))


def _uuid(value: object) -> UUID:
    return UUID(str(value))


class _AutomatedDecisionAppliedSubscriber(_CooldownSubscriber):
    """`reports.automated_decision.applied` with decision_type invitation_cooldown → automated
    row keyed by the decision, until = ends_at."""

    name = COOLDOWN_AUTOMATED_APPLIED_SUBSCRIBER
    event_name = reports_events.AUTOMATED_DECISION_APPLIED
    event_version = reports_events.AUTOMATED_DECISION_APPLIED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if p.get("decision_type") != INVITATION_COOLDOWN or p.get("ends_at") is None:
            return
        await self._projection(session).apply(
            user_id=_uuid(p["user_id"]),
            source="automated",
            decision_id=_uuid(p["automated_decision_id"]),
            applied_at=_time(p["applied_at"]),
            until=_time(p["ends_at"]),
            case_id=None,
        )


class _AutomatedDecisionLiftedSubscriber(_CooldownSubscriber):
    """`reports.automated_decision.lifted` → end the row, whatever the lift reason."""

    name = COOLDOWN_AUTOMATED_LIFTED_SUBSCRIBER
    event_name = reports_events.AUTOMATED_DECISION_LIFTED
    event_version = reports_events.AUTOMATED_DECISION_LIFTED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if p.get("decision_type") != INVITATION_COOLDOWN:
            return
        await self._projection(session).end(
            decision_id=_uuid(p["automated_decision_id"]),
            lift_reason=str(p["lift_reason"]),
            ended_at=_time(p["lifted_at"]),
        )


class _ModerationActionAppliedSubscriber(_CooldownSubscriber):
    """`reports.moderation_action.applied` restrict with restriction_kind invitation_cooldown →
    moderator row keyed by the action id."""

    name = COOLDOWN_ACTION_APPLIED_SUBSCRIBER
    event_name = reports_events.MODERATION_ACTION_APPLIED
    event_version = reports_events.MODERATION_ACTION_APPLIED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if (
            p.get("action_type") != "restrict"
            or p.get("restriction_kind") != INVITATION_COOLDOWN
            or p.get("subject_user_id") is None
            or p.get("ends_at") is None
        ):
            return
        await self._projection(session).apply(
            user_id=_uuid(p["subject_user_id"]),
            source="moderator",
            decision_id=_uuid(p["action_id"]),
            applied_at=_time(p["starts_at"]),
            until=_time(p["ends_at"]),
            case_id=None if p.get("case_id") is None else _uuid(p["case_id"]),
        )


class _ModerationActionRevertedSubscriber(_CooldownSubscriber):
    """`reports.moderation_action.reverted` → end the row of `reverted_action_id`."""

    name = COOLDOWN_ACTION_REVERTED_SUBSCRIBER
    event_name = reports_events.MODERATION_ACTION_REVERTED
    event_version = reports_events.MODERATION_ACTION_REVERTED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if p.get("restriction_kind") != INVITATION_COOLDOWN:
            return
        await self._projection(session).end(
            decision_id=_uuid(p["reverted_action_id"]),
            lift_reason=str(p["lift_reason"]),
            ended_at=_time(p["occurred_at"]),
        )


class _ModerationActionEndedSubscriber(_CooldownSubscriber):
    """`reports.moderation_action.ended` → end the row of `action_id`."""

    name = COOLDOWN_ACTION_ENDED_SUBSCRIBER
    event_name = reports_events.MODERATION_ACTION_ENDED
    event_version = reports_events.MODERATION_ACTION_ENDED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if p.get("restriction_kind") != INVITATION_COOLDOWN:
            return
        await self._projection(session).end(
            decision_id=_uuid(p["action_id"]),
            lift_reason=str(p["lift_reason"]),
            ended_at=_time(p["ended_at"]),
        )


def cooldown_projection_subscribers(
    cooldowns_for: CooldownsFor, outbox_for: OutboxFor
) -> tuple[Subscriber, ...]:
    return (
        _AutomatedDecisionAppliedSubscriber(cooldowns_for, outbox_for),
        _AutomatedDecisionLiftedSubscriber(cooldowns_for, outbox_for),
        _ModerationActionAppliedSubscriber(cooldowns_for, outbox_for),
        _ModerationActionRevertedSubscriber(cooldowns_for, outbox_for),
        _ModerationActionEndedSubscriber(cooldowns_for, outbox_for),
    )


class _MarkReportedSubscriber(Subscriber):
    name = MARK_REPORTED_SUBSCRIBER
    event_name = reports_events.CASE_CREATED
    event_version = reports_events.CASE_CREATED_VERSION

    def __init__(self, invitations_for: Callable[[AsyncSession], InvitationRepository]) -> None:
        self._invitations_for = invitations_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if p.get("target_type") != "invitation":
            return
        await MarkInvitationReportedUseCase(self._invitations_for(session)).execute(
            _uuid(p["target_id"]), _uuid(p["case_id"]), _time(p["created_at"])
        )


def mark_reported_subscriber(
    invitations_for: Callable[[AsyncSession], InvitationRepository],
) -> Subscriber:
    return _MarkReportedSubscriber(invitations_for)


InvitationsFor = Callable[[AsyncSession], InvitationRepository]
LinksFor = Callable[[AsyncSession], PrivateLinkRepository]


class _EraseOnUserDeletedSubscriber(Subscriber):
    name = ERASE_ON_USER_DELETED_SUBSCRIBER
    event_name = users_events.USER_DELETED
    event_version = users_events.USER_DELETED_VERSION

    def __init__(self, invitations_for: InvitationsFor, links_for: LinksFor) -> None:
        self._invitations_for = invitations_for
        self._links_for = links_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        await EraseUserInvitationsUseCase(
            self._invitations_for(session), self._links_for(session)
        ).erase(_uuid(p["user_id"]), p.get("held_scopes", []))


class _EraseOnHoldReleasedSubscriber(Subscriber):
    name = ERASE_ON_HOLD_RELEASED_SUBSCRIBER
    event_name = users_events.LEGAL_HOLD_RELEASED
    event_version = users_events.LEGAL_HOLD_RELEASED_VERSION

    def __init__(self, invitations_for: InvitationsFor, links_for: LinksFor) -> None:
        self._invitations_for = invitations_for
        self._links_for = links_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        await EraseUserInvitationsUseCase(
            self._invitations_for(session), self._links_for(session)
        ).release(str(p["module"]), [_uuid(i) for i in p.get("object_ids", [])])


class _WithholdOnBlockSubscriber(Subscriber):
    name = WITHHOLD_ON_BLOCK_SUBSCRIBER
    event_name = blocks_events.BLOCK_CREATED
    event_version = blocks_events.BLOCK_CREATED_VERSION

    def __init__(self, invitations_for: InvitationsFor) -> None:
        self._invitations_for = invitations_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        await WithholdBlockedInvitationsUseCase(self._invitations_for(session)).execute(
            _uuid(p["blocker_id"]), _uuid(p["blocked_id"])
        )


def erasure_and_block_subscribers(
    invitations_for: InvitationsFor, links_for: LinksFor
) -> tuple[Subscriber, ...]:
    return (
        _EraseOnUserDeletedSubscriber(invitations_for, links_for),
        _EraseOnHoldReleasedSubscriber(invitations_for, links_for),
        _WithholdOnBlockSubscriber(invitations_for),
    )
