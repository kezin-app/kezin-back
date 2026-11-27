import logging
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.users.application.dto import DocumentTookEffect
from app.modules.users.domain.entities import DocumentVersion, NewConsentRecord
from app.modules.users.domain.enums import ConsentMethod, ConsentType
from app.modules.users.domain.events import consent_changed_event
from app.modules.users.domain.interfaces.repositories import ConsentRepository
from app.modules.users.domain.rules.consent_changes import (
    C5_DOCUMENT_TYPE,
    RESET_BATCH_SIZE,
    needs_text_change_reset,
)

logger = logging.getLogger(__name__)


class ResetMarketingConsentsUseCase:
    """Closes granted C5 consents after a material change of the C5 text (users.md §2.2, §6.2;
    BRQ-10 A8; subscriber `users.reset_marketing_consents`).

    Acts only on `consent_c5_marketing` with `requires_reconsent`. Every user whose latest C5 is
    granted on an older C5 text gets a record `granted = false`, method `text_changed`, with the
    new C5 version, and one `users.consent.changed`. Users are paged by id in batches inside the
    caller's transaction; it never commits. A grant already on the new version is left alone,
    so a redelivery (or a later re-grant) is untouched. The record is written only while the row
    read is still the user's latest C5 row, so a change slipped in meanwhile is not overridden,
    and the event is emitted only for a written row.
    """

    def __init__(
        self,
        consents: ConsentRepository,
        outbox: EventOutbox,
        clock: Clock = utc_now,
        batch_size: int = RESET_BATCH_SIZE,
    ) -> None:
        self._consents = consents
        self._outbox = outbox
        self._clock = clock
        self._batch_size = batch_size

    async def execute(self, change: DocumentTookEffect) -> int:
        """Returns the number of consents closed."""
        if change.document_type != C5_DOCUMENT_TYPE or not change.requires_reconsent:
            return 0
        now = self._clock()
        reset = NewConsentRecord(
            consent_type=ConsentType.C5,
            granted=False,
            documents=(DocumentVersion(document_type=C5_DOCUMENT_TYPE, version=change.version),),
            method=ConsentMethod.TEXT_CHANGED,
        )
        closed = 0
        after: UUID | None = None
        while True:
            batch = await self._consents.list_latest_granted_c5_records(after, self._batch_size)
            for latest in batch:
                if needs_text_change_reset(latest, change.version):
                    record = await self._consents.insert_consent_record_if_latest(
                        latest, reset, now
                    )
                    if record is not None:
                        await self._outbox.emit(consent_changed_event(record))
                        closed += 1
            if len(batch) < self._batch_size:
                break
            after = batch[-1].user_id
        logger.info("users_marketing_consents_reset version=%s closed=%s", change.version, closed)
        return closed
