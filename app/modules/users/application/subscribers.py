"""Event subscribers users declares (users.md §6.2). The composition root builds them with their
repositories and lists them in `build_subscribers()`."""

import logging
from collections.abc import Callable
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.legal_documents import DOCUMENT_TOOK_EFFECT, DOCUMENT_TOOK_EFFECT_VERSION
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.users.application.mappers.document_took_effect_mapper import (
    parse_document_took_effect,
)
from app.modules.users.application.use_cases.reset_marketing_consents import (
    ResetMarketingConsentsUseCase,
)
from app.modules.users.domain.interfaces.repositories import ConsentRepository

logger = logging.getLogger(__name__)

RESET_MARKETING_CONSENTS_SUBSCRIBER: Final = "users.reset_marketing_consents"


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
