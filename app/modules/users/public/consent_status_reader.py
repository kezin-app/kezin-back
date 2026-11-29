"""users `ConsentStatusReader` over the consent records (`_ports.md`; users.md §2.2; BRQ-01 A22;
BRQ-14 A3; BRQ-10 S2, R3, AC7).

`has_pending_consents` applies the rule behind `pending_consents` (`pending_c1_document_types`)
to the same inputs, so auth's `consent_required` agrees with `/v1/users/me`. The C5 reads use
the latest C5 record and are made at send time; notifications keeps no copy.
"""

from collections.abc import Collection, Mapping, Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.legal_documents import LegalDocumentVersionReader
from app.modules.users.domain.enums import ConsentType
from app.modules.users.domain.rules.legal_document_versions import pending_c1_document_types
from app.modules.users.domain.rules.registration_documents import C1_DOCUMENT_TYPES
from app.modules.users.infrastructure.persistence.sqlalchemy_consent_repository import (
    SqlAlchemyConsentRepository,
)


class UsersConsentStatusReader:
    def __init__(self, session: AsyncSession, legal_documents: LegalDocumentVersionReader) -> None:
        self._consents = SqlAlchemyConsentRepository(session)
        self._legal_documents = legal_documents

    async def has_pending_consents(self, user_id: UUID) -> bool:
        latest_c1 = (await self._consents.get_latest_consent_records(user_id)).get(ConsentType.C1)
        baselines = await self._legal_documents.get_reconsent_baselines(C1_DOCUMENT_TYPES)
        return bool(
            pending_c1_document_types(None if latest_c1 is None else latest_c1.documents, baselines)
        )

    async def get_marketing_consents(self, user_ids: Collection[UUID]) -> Mapping[UUID, bool]:
        return await self._consents.get_marketing_consents(user_ids)

    async def list_marketing_consenting_user_ids(self, offset: int, limit: int) -> Sequence[UUID]:
        if offset < 0 or limit < 1:
            raise ValueError("offset must be >= 0 and limit >= 1")
        return await self._consents.list_marketing_consenting_user_ids(offset, limit)
