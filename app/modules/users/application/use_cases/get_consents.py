from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.legal_documents import LegalDocumentVersionReader
from app.modules.users.application.dto import ConsentsDto
from app.modules.users.application.mappers.consents_mapper import to_consents_dto
from app.modules.users.application.operations.compute_pending_consents_operation import (
    compute_pending_consents,
)
from app.modules.users.domain.enums import ConsentType
from app.modules.users.domain.interfaces.repositories import ConsentRepository, UnitOfWork
from app.modules.users.domain.rules.consent_changes import is_reset_notice_due


class GetConsentsUseCase:
    """`users_get_consents` (users.yaml; BRQ-02 S4.2, R6; BRQ-01 A22; BRQ-10 S2, A8, R3).

    Each consent is its latest record; `pending_consents` is computed on read. The response
    that shows the C5 reset notice (`reset_due_to_text_change`) marks it seen and commits, so the
    notice is shown once (D-E3-13); any other read writes nothing.
    """

    def __init__(
        self,
        consents: ConsentRepository,
        legal_documents: LegalDocumentVersionReader,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._consents = consents
        self._legal_documents = legal_documents
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, language: str) -> ConsentsDto:
        latest = await self._consents.get_latest_consent_records(user_id)
        c1 = latest.get(ConsentType.C1)
        pending = await compute_pending_consents(
            self._legal_documents,
            latest_c1_documents=None if c1 is None else c1.documents,
            language=language,
        )
        consents = to_consents_dto(latest, pending)
        c5 = latest.get(ConsentType.C5)
        if c5 is not None and is_reset_notice_due(c5):
            await self._consents.mark_reset_notice_seen(c5.id, self._clock())
            await self._commit()
        return consents

    async def _commit(self) -> None:
        try:
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
