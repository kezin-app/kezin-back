"""users `ParticipantEligibilityReader` (`_ports.md`; BRQ-05 4.3, A2, R1; BRQ-01 R6, S6, A22;
Decision Q-GENDER).

The status is the stored derived status, `phone_verified` comes from auth's `IdentityReader`,
the participant acknowledgment is current when its latest row is not older than the re-consent
baselines (users.md §2.3), and `age_years` is the age on the given date. The date of birth never
leaves users.
"""

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.eligibility import ParticipantEligibility
from app.common.contracts.identity import IdentityReader
from app.common.contracts.legal_documents import LegalDocumentVersionReader
from app.modules.users.domain.enums import AcknowledgmentType, Gender, UserStatus
from app.modules.users.domain.exceptions import AppAccountMissingError
from app.modules.users.domain.rules.acknowledgments import (
    is_acknowledgment_current,
    required_document_types,
)
from app.modules.users.domain.rules.age import age_in_years
from app.modules.users.infrastructure.persistence.sqlalchemy_consent_repository import (
    SqlAlchemyConsentRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel


class UsersParticipantEligibilityReader:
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

    async def get_eligibility(self, user_id: UUID, on: date) -> ParticipantEligibility:
        """Raises `LookupError` for an unknown user and `AppAccountMissingError` for a row
        without a date of birth (a staff row or an erased one): the consumer asks only for its
        signed-in caller, so both are defects."""
        row = (
            await self._session.execute(
                select(UserModel.status, UserModel.date_of_birth, UserModel.gender).where(
                    UserModel.id == user_id
                )
            )
        ).one_or_none()
        if row is None:
            raise LookupError(f"no users row {user_id}")
        if row.date_of_birth is None:
            raise AppAccountMissingError(f"users row {user_id} has no date of birth")
        phone = (await self._identities.get_phone_status([user_id]))[user_id]
        latest = (await self._consents.get_latest_acknowledgments(user_id)).get(
            AcknowledgmentType.PARTICIPANT
        )
        baselines = await self._legal_documents.get_reconsent_baselines(
            required_document_types(AcknowledgmentType.PARTICIPANT)
        )
        return ParticipantEligibility(
            account_status=UserStatus(row.status).value,
            phone_verified=phone.phone_verified,
            participant_acknowledgment_accepted=is_acknowledgment_current(
                AcknowledgmentType.PARTICIPANT,
                None if latest is None else latest.documents,
                baselines,
            ),
            age_years=age_in_years(row.date_of_birth, on),
            gender=None if row.gender is None else Gender(row.gender).value,
        )
