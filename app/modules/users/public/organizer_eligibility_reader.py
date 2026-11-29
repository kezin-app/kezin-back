"""users `OrganizerEligibilityReader` (`_ports.md`; BRQ-04 R1, 4.3; BRQ-01 R6, S6, A22).

The status is the stored derived status, `phone_verified` comes from auth's `IdentityReader`,
and the organizer acknowledgment is current when its latest row is not older than the
re-consent baselines (users.md §2.3).
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.eligibility import OrganizerEligibility
from app.common.contracts.identity import IdentityReader
from app.common.contracts.legal_documents import LegalDocumentVersionReader
from app.modules.users.domain.enums import AcknowledgmentType, UserStatus
from app.modules.users.domain.rules.acknowledgments import (
    is_acknowledgment_current,
    required_document_types,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_consent_repository import (
    SqlAlchemyConsentRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel


class UsersOrganizerEligibilityReader:
    def __init__(
        self,
        session: AsyncSession,
        identities: IdentityReader,
        legal_documents: LegalDocumentVersionReader,
    ) -> None:
        self._session = session
        self._consents = SqlAlchemyConsentRepository(session)
        self._identities = identities
        self._legal_documents = legal_documents

    async def get_eligibility(self, user_id: UUID) -> OrganizerEligibility:
        """Raises `LookupError` for an unknown user: the consumer asks only for its signed-in
        caller, so a missing row is a defect."""
        status = await self._session.scalar(select(UserModel.status).where(UserModel.id == user_id))
        if status is None:
            raise LookupError(f"no users row {user_id}")
        phone = (await self._identities.get_phone_status([user_id]))[user_id]
        latest = (await self._consents.get_latest_acknowledgments(user_id)).get(
            AcknowledgmentType.ORGANIZER
        )
        baselines = await self._legal_documents.get_reconsent_baselines(
            required_document_types(AcknowledgmentType.ORGANIZER)
        )
        return OrganizerEligibility(
            account_status=UserStatus(status).value,
            phone_verified=phone.phone_verified,
            organizer_acknowledgment_accepted=is_acknowledgment_current(
                AcknowledgmentType.ORGANIZER,
                None if latest is None else latest.documents,
                baselines,
            ),
        )
