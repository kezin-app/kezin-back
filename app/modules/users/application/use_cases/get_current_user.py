from collections.abc import Mapping
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.identity import IdentityReader
from app.common.contracts.legal_documents import (
    LegalDocumentType,
    LegalDocumentVersion,
    LegalDocumentVersionReader,
)
from app.modules.users.application.dto import (
    AcknowledgmentStateDto,
    CurrentUserDto,
    PendingConsentDto,
)
from app.modules.users.application.operations.sync_effective_language_operation import (
    sync_effective_language,
)
from app.modules.users.domain.entities import Acknowledgment, DocumentVersion
from app.modules.users.domain.enums import AcknowledgmentType, ConsentType
from app.modules.users.domain.exceptions import AppAccountMissingError
from app.modules.users.domain.interfaces.repositories import AccountRepository, UnitOfWork
from app.modules.users.domain.rules.acknowledgments import (
    ORGANIZER_DOCUMENT_TYPES,
    is_acknowledgment_current,
    required_document_types,
)
from app.modules.users.domain.rules.legal_document_versions import pending_c1_document_types
from app.modules.users.domain.rules.registration_documents import C1_DOCUMENT_TYPES

_BASELINE_DOCUMENT_TYPES: tuple[LegalDocumentType, ...] = tuple(
    dict.fromkeys((*C1_DOCUMENT_TYPES, *ORGANIZER_DOCUMENT_TYPES))
)


class GetCurrentUserUseCase:
    """`users_get_current_user` (users.yaml; BRQ-01 S4.3, S6, A22, R6; BRQ-02 S4; BRQ-14 A3).

    Allowed in a restricted session. Syncs the effective language first (D-11) and commits
    only when it wrote. The phone and the sign-in methods are the caller's own, read through
    `IdentityReader`. `pending_consents` lists each C1 document whose re-consent baseline is
    newer than the latest C1 record (users.md §2.2); each acknowledgment state is computed from
    the latest row of its type against the current versions (users.md §2.3).
    """

    def __init__(
        self,
        accounts: AccountRepository,
        identities: IdentityReader,
        legal_documents: LegalDocumentVersionReader,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._accounts = accounts
        self._identities = identities
        self._legal_documents = legal_documents
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, request_language: str) -> CurrentUserDto:
        account = await self._accounts.get_account(user_id)
        if account is None or account.display_name is None:
            raise AppAccountMissingError()
        settings = await sync_effective_language(
            self._accounts,
            user_id=user_id,
            settings=account.settings,
            request_language=request_language,
            now=self._clock(),
        )
        if settings is not account.settings:
            await self._commit()

        phone_status = (await self._identities.get_phone_status([user_id]))[user_id]
        sign_in_methods = await self._identities.get_sign_in_methods(user_id)
        baselines = await self._legal_documents.get_reconsent_baselines(_BASELINE_DOCUMENT_TYPES)
        acknowledgments = await self._accounts.get_latest_acknowledgments(user_id)
        latest_c1 = await self._accounts.get_latest_consent_record(user_id, ConsentType.C1)
        pending_types = pending_c1_document_types(
            None if latest_c1 is None else latest_c1.documents, baselines
        )
        current_versions = await self._legal_documents.get_current_versions(
            tuple(dict.fromkeys((*ORGANIZER_DOCUMENT_TYPES, *pending_types))), request_language
        )

        return CurrentUserDto(
            user_id=account.user_id,
            status=account.status,
            display_name=account.display_name,
            phone=phone_status.phone_e164,
            phone_verified=phone_status.phone_verified,
            sign_in_methods=sign_in_methods,
            settings=settings,
            participant_acknowledgment=_acknowledgment_state(
                AcknowledgmentType.PARTICIPANT, acknowledgments, baselines, current_versions
            ),
            organizer_acknowledgment=_acknowledgment_state(
                AcknowledgmentType.ORGANIZER, acknowledgments, baselines, current_versions
            ),
            pending_consents=tuple(
                _pending_consent(current_versions[document_type]) for document_type in pending_types
            ),
            is_commercial=account.is_commercial,
            created_at=account.created_at,
        )

    async def _commit(self) -> None:
        try:
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise


def _acknowledgment_state(
    acknowledgment_type: AcknowledgmentType,
    acknowledgments: Mapping[AcknowledgmentType, Acknowledgment],
    baselines: Mapping[str, str],
    current_versions: Mapping[str, LegalDocumentVersion],
) -> AcknowledgmentStateDto:
    latest = acknowledgments.get(acknowledgment_type)
    return AcknowledgmentStateDto(
        is_current=is_acknowledgment_current(
            acknowledgment_type, None if latest is None else latest.documents, baselines
        ),
        required_documents=tuple(
            DocumentVersion(
                document_type=document_type, version=current_versions[document_type].version
            )
            for document_type in required_document_types(acknowledgment_type)
        ),
    )


def _pending_consent(version: LegalDocumentVersion) -> PendingConsentDto:
    return PendingConsentDto(
        consent_type=ConsentType.C1,
        document=DocumentVersion(document_type=version.document_type, version=version.version),
        title=version.title,
        effective_at=version.effective_at,
        document_id=version.document_id,
    )
