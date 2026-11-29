"""Event subscribers users declares (users.md §6.2). The composition root builds them with their
repositories and lists them in `build_subscribers()`."""

import logging
from collections.abc import Callable, Mapping
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore
from app.common.contracts.accounts import AccountReader
from app.common.contracts.identity import IdentityReader
from app.common.contracts.legal_documents import DOCUMENT_TOOK_EFFECT, DOCUMENT_TOOK_EFFECT_VERSION
from app.common.contracts.reports_events import (
    AGE_CHECK_CONFIRMED,
    AGE_CHECK_CONFIRMED_VERSION,
    AGE_CHECK_EXPIRED,
    AGE_CHECK_EXPIRED_VERSION,
    MODERATION_ACTION_APPLIED,
    MODERATION_ACTION_APPLIED_VERSION,
    MODERATION_ACTION_ENDED,
    MODERATION_ACTION_ENDED_VERSION,
    MODERATION_ACTION_REVERTED,
    MODERATION_ACTION_REVERTED_VERSION,
)
from app.common.contracts.sessions import SessionService
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.users.application.dto import ModerationHoldEnd
from app.modules.users.application.mappers.document_took_effect_mapper import (
    parse_document_took_effect,
)
from app.modules.users.application.mappers.moderation_event_mapper import (
    parse_age_check,
    parse_moderation_action_applied,
    parse_moderation_action_ended,
    parse_moderation_action_reverted,
)
from app.modules.users.application.use_cases.apply_moderation_action import (
    ApplyModerationActionUseCase,
)
from app.modules.users.application.use_cases.release_moderation_hold import (
    ReleaseModerationHoldUseCase,
)
from app.modules.users.application.use_cases.reset_marketing_consents import (
    ResetMarketingConsentsUseCase,
)
from app.modules.users.application.use_cases.start_under_age_deletion import (
    StartUnderAgeDeletionUseCase,
)
from app.modules.users.domain.enums import HoldReleaseCause
from app.modules.users.domain.interfaces.repositories import (
    AccountDeletionRepository,
    AccountHoldRepository,
    ConsentRepository,
    IdentityFlagRepository,
)

logger = logging.getLogger(__name__)

RESET_MARKETING_CONSENTS_SUBSCRIBER: Final = "users.reset_marketing_consents"
APPLY_MODERATION_HOLD_SUBSCRIBER: Final = "users.apply_moderation_hold"
RELEASE_REVERTED_HOLD_SUBSCRIBER: Final = "users.release_reverted_hold"
RELEASE_ENDED_HOLD_SUBSCRIBER: Final = "users.release_ended_hold"
DELETE_ON_AGE_CHECK_EXPIRED_SUBSCRIBER: Final = "users.delete_on_age_check_expired"
DELETE_ON_AGE_CHECK_CONFIRMED_SUBSCRIBER: Final = "users.delete_on_age_check_confirmed"


class _ResetMarketingConsentsSubscriber(Subscriber):
    """`legal_documents.document.took_effect` → close granted C5 consents (BRQ-10 A8)."""

    name = RESET_MARKETING_CONSENTS_SUBSCRIBER
    event_name = DOCUMENT_TOOK_EFFECT
    event_version = DOCUMENT_TOOK_EFFECT_VERSION

    def __init__(
        self,
        consents_for: Callable[[AsyncSession], ConsentRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._consents_for = consents_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        change = parse_document_took_effect(event.payload)
        closed = await ResetMarketingConsentsUseCase(
            self._consents_for(session), self._outbox_for(session)
        ).execute(change)
        logger.info(
            "users_took_effect_handled outbox_id=%s document_type=%s closed=%s",
            event.outbox_id,
            change.document_type,
            closed,
        )


def reset_marketing_consents_subscriber(
    consents_for: Callable[[AsyncSession], ConsentRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _ResetMarketingConsentsSubscriber(consents_for, outbox_for)


class _ApplyModerationHoldSubscriber(Subscriber):
    """`reports.moderation_action.applied` → suspension or ban hold (BRQ-13 A6, A7)."""

    name = APPLY_MODERATION_HOLD_SUBSCRIBER
    event_name = MODERATION_ACTION_APPLIED
    event_version = MODERATION_ACTION_APPLIED_VERSION

    def __init__(
        self,
        holds_for: Callable[[AsyncSession], AccountHoldRepository],
        accounts_for: Callable[[AsyncSession], AccountReader],
        identities_for: Callable[[AsyncSession], IdentityReader],
        flags_for: Callable[[AsyncSession], IdentityFlagRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        sessions: SessionService,
        access_state: AccessStateStore,
    ) -> None:
        self._holds_for = holds_for
        self._accounts_for = accounts_for
        self._identities_for = identities_for
        self._flags_for = flags_for
        self._outbox_for = outbox_for
        self._sessions = sessions
        self._access_state = access_state

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        action = parse_moderation_action_applied(event.payload)
        if action is None:
            logger.info("users_moderation_ignored outbox_id=%s", event.outbox_id)
            return
        acted = await ApplyModerationActionUseCase(
            self._holds_for(session),
            self._accounts_for(session),
            self._identities_for(session),
            self._flags_for(session),
            self._outbox_for(session),
            self._sessions,
            self._access_state,
            session,
        ).execute(action)
        logger.info("users_moderation_applied outbox_id=%s acted=%s", event.outbox_id, acted)


class _ReleaseHoldSubscriber(Subscriber):
    """`reports.moderation_action.reverted` / `ended` → release the matching hold only."""

    def __init__(
        self,
        *,
        name: str,
        event_name: str,
        event_version: int,
        cause: HoldReleaseCause,
        parse: Callable[[Mapping[str, Any]], ModerationHoldEnd | None],
        holds_for: Callable[[AsyncSession], AccountHoldRepository],
        accounts_for: Callable[[AsyncSession], AccountReader],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        sessions: SessionService,
        access_state: AccessStateStore,
    ) -> None:
        self.name = name
        self.event_name = event_name
        self.event_version = event_version
        self._cause = cause
        self._parse = parse
        self._holds_for = holds_for
        self._accounts_for = accounts_for
        self._outbox_for = outbox_for
        self._sessions = sessions
        self._access_state = access_state

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        end = self._parse(event.payload)
        if end is None:
            logger.info("users_moderation_ignored outbox_id=%s", event.outbox_id)
            return
        result = await ReleaseModerationHoldUseCase(
            self._holds_for(session),
            self._accounts_for(session),
            self._outbox_for(session),
            self._sessions,
            self._access_state,
            session,
        ).execute(end, self._cause)
        logger.info(
            "users_moderation_released outbox_id=%s cause=%s released=%s status_changed=%s",
            event.outbox_id,
            self._cause.value,
            result.released,
            result.status_changed,
        )


class _AgeCheckDeletionSubscriber(Subscriber):
    """`reports.age_check.expired` / `confirmed` → the `under_age` deletion (BRQ-13 A7)."""

    def __init__(
        self,
        *,
        name: str,
        event_name: str,
        event_version: int,
        holds_for: Callable[[AsyncSession], AccountHoldRepository],
        deletions_for: Callable[[AsyncSession], AccountDeletionRepository],
        consents_for: Callable[[AsyncSession], ConsentRepository],
        accounts_for: Callable[[AsyncSession], AccountReader],
        working_days_for: Callable[[AsyncSession], WorkingDayCalendarReader],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        sessions: SessionService,
        access_state: AccessStateStore,
    ) -> None:
        self.name = name
        self.event_name = event_name
        self.event_version = event_version
        self._holds_for = holds_for
        self._deletions_for = deletions_for
        self._consents_for = consents_for
        self._accounts_for = accounts_for
        self._working_days_for = working_days_for
        self._outbox_for = outbox_for
        self._sessions = sessions
        self._access_state = access_state

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        started = await StartUnderAgeDeletionUseCase(
            self._holds_for(session),
            self._deletions_for(session),
            self._consents_for(session),
            self._accounts_for(session),
            self._working_days_for(session),
            self._outbox_for(session),
            self._sessions,
            self._access_state,
            session,
        ).execute(parse_age_check(event.payload))
        logger.info("users_age_check_handled outbox_id=%s started=%s", event.outbox_id, started)


def apply_moderation_hold_subscriber(
    *,
    holds_for: Callable[[AsyncSession], AccountHoldRepository],
    accounts_for: Callable[[AsyncSession], AccountReader],
    identities_for: Callable[[AsyncSession], IdentityReader],
    flags_for: Callable[[AsyncSession], IdentityFlagRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    sessions: SessionService,
    access_state: AccessStateStore,
) -> Subscriber:
    return _ApplyModerationHoldSubscriber(
        holds_for, accounts_for, identities_for, flags_for, outbox_for, sessions, access_state
    )


def release_reverted_hold_subscriber(
    *,
    holds_for: Callable[[AsyncSession], AccountHoldRepository],
    accounts_for: Callable[[AsyncSession], AccountReader],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    sessions: SessionService,
    access_state: AccessStateStore,
) -> Subscriber:
    return _ReleaseHoldSubscriber(
        name=RELEASE_REVERTED_HOLD_SUBSCRIBER,
        event_name=MODERATION_ACTION_REVERTED,
        event_version=MODERATION_ACTION_REVERTED_VERSION,
        cause=HoldReleaseCause.MODERATION_REVERTED,
        parse=parse_moderation_action_reverted,
        holds_for=holds_for,
        accounts_for=accounts_for,
        outbox_for=outbox_for,
        sessions=sessions,
        access_state=access_state,
    )


def release_ended_hold_subscriber(
    *,
    holds_for: Callable[[AsyncSession], AccountHoldRepository],
    accounts_for: Callable[[AsyncSession], AccountReader],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    sessions: SessionService,
    access_state: AccessStateStore,
) -> Subscriber:
    return _ReleaseHoldSubscriber(
        name=RELEASE_ENDED_HOLD_SUBSCRIBER,
        event_name=MODERATION_ACTION_ENDED,
        event_version=MODERATION_ACTION_ENDED_VERSION,
        cause=HoldReleaseCause.MODERATION_ENDED,
        parse=parse_moderation_action_ended,
        holds_for=holds_for,
        accounts_for=accounts_for,
        outbox_for=outbox_for,
        sessions=sessions,
        access_state=access_state,
    )


def delete_on_age_check_subscribers(
    *,
    holds_for: Callable[[AsyncSession], AccountHoldRepository],
    deletions_for: Callable[[AsyncSession], AccountDeletionRepository],
    consents_for: Callable[[AsyncSession], ConsentRepository],
    accounts_for: Callable[[AsyncSession], AccountReader],
    working_days_for: Callable[[AsyncSession], WorkingDayCalendarReader],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    sessions: SessionService,
    access_state: AccessStateStore,
) -> tuple[Subscriber, Subscriber]:
    """The expired and the confirmed age check start the same deletion."""

    def build(name: str, event_name: str, event_version: int) -> Subscriber:
        return _AgeCheckDeletionSubscriber(
            name=name,
            event_name=event_name,
            event_version=event_version,
            holds_for=holds_for,
            deletions_for=deletions_for,
            consents_for=consents_for,
            accounts_for=accounts_for,
            working_days_for=working_days_for,
            outbox_for=outbox_for,
            sessions=sessions,
            access_state=access_state,
        )

    return (
        build(DELETE_ON_AGE_CHECK_EXPIRED_SUBSCRIBER, AGE_CHECK_EXPIRED, AGE_CHECK_EXPIRED_VERSION),
        build(
            DELETE_ON_AGE_CHECK_CONFIRMED_SUBSCRIBER,
            AGE_CHECK_CONFIRMED,
            AGE_CHECK_CONFIRMED_VERSION,
        ),
    )
