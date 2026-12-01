import asyncio
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.identity import IdentityProvider, PhoneStatus
from app.common.contracts.legal_documents import LegalDocumentType, LegalDocumentVersion
from app.modules.users.application.dto import AcknowledgmentStateDto, CurrentUserDto
from app.modules.users.application.use_cases.get_current_user import GetCurrentUserUseCase
from app.modules.users.domain.entities import (
    Acknowledgment,
    ConsentRecord,
    DocumentVersion,
)
from app.modules.users.domain.enums import (
    AcknowledgmentType,
    ConsentMethod,
    ConsentType,
    Language,
    UserStatus,
)
from app.modules.users.domain.exceptions import AppAccountMissingError
from tests.users.fakes import (
    AccountRepositoryFake,
    ConsentRepositoryFake,
    UnitOfWorkSpy,
    make_app_account,
)

EFFECTIVE_AT = datetime(2026, 11, 1, tzinfo=UTC)
PHONE = "+77010000001"


class IdentityReaderStub:
    def __init__(self, phone: str | None, methods: tuple[IdentityProvider, ...]) -> None:
        self._phone = phone
        self._methods = methods

    async def get_sign_in_methods(self, user_id: UUID) -> tuple[IdentityProvider, ...]:
        return self._methods

    async def get_phone_status(self, user_ids: Sequence[UUID]) -> Mapping[UUID, PhoneStatus]:
        return {
            user_id: PhoneStatus(phone_verified=self._phone is not None, phone_e164=self._phone)
            for user_id in user_ids
        }


class LegalDocumentsStub:
    """Current versions per type (default `1.0`) and re-consent baselines."""

    def __init__(
        self,
        current: Mapping[str, str] | None = None,
        baselines: Mapping[str, str] | None = None,
    ) -> None:
        self._current = dict(current or {})
        self._baselines = dict(baselines or {})
        self.languages: list[str] = []

    async def get_current_versions(
        self, document_types: Collection[LegalDocumentType], language: str
    ) -> Mapping[str, LegalDocumentVersion]:
        self.languages.append(language)
        return {
            document_type: LegalDocumentVersion(
                document_id=uuid4(),
                document_type=document_type,
                version=self._current.get(document_type, "1.0"),
                effective_at=EFFECTIVE_AT,
                requires_reconsent=document_type in self._baselines,
                title=f"{document_type} ({language})",
            )
            for document_type in document_types
        }

    async def get_reconsent_baselines(
        self, document_types: Collection[LegalDocumentType]
    ) -> Mapping[str, str]:
        return {key: value for key, value in self._baselines.items() if key in document_types}


def _documents(*pairs: tuple[LegalDocumentType, str]) -> tuple[DocumentVersion, ...]:
    return tuple(DocumentVersion(document_type=type_, version=version) for type_, version in pairs)


def _c1_record(user_id: UUID, version: str, minutes: int = 0) -> ConsentRecord:
    return ConsentRecord(
        id=uuid4(),
        user_id=user_id,
        consent_type=ConsentType.C1,
        granted=True,
        documents=_documents(
            ("terms_of_service", version),
            ("privacy_policy", version),
            ("personal_data_consent", version),
        ),
        method=ConsentMethod.REGISTRATION,
        recorded_at=EFFECTIVE_AT + timedelta(minutes=minutes),
    )


def _run(
    accounts: AccountRepositoryFake,
    *,
    consents: ConsentRepositoryFake | None = None,
    identities: IdentityReaderStub | None = None,
    legal_documents: LegalDocumentsStub | None = None,
    unit_of_work: UnitOfWorkSpy | None = None,
    request_language: str = "ru",
    media: Any = None,
) -> CurrentUserDto:
    assert accounts.account is not None
    use_case = GetCurrentUserUseCase(
        accounts,
        consents or ConsentRepositoryFake(),
        identities or IdentityReaderStub(PHONE, ("phone",)),
        legal_documents or LegalDocumentsStub(),
        unit_of_work or UnitOfWorkSpy(),
        media,
    )
    return asyncio.run(use_case.execute(accounts.account.user_id, request_language))


def test_a_fresh_account_reads_its_phone_methods_and_unacknowledged_states() -> None:
    account = make_app_account()
    accounts = AccountRepositoryFake(account)
    consents = ConsentRepositoryFake(_c1_record(account.user_id, "1.0"))
    unit_of_work = UnitOfWorkSpy()

    result = _run(accounts, consents=consents, unit_of_work=unit_of_work)

    assert (result.user_id, result.status, result.display_name) == (
        account.user_id,
        UserStatus.ACTIVE,
        "Synthetic Person",
    )
    assert (result.phone, result.phone_verified, result.sign_in_methods) == (
        PHONE,
        True,
        ("phone",),
    )
    assert result.participant_acknowledgment == AcknowledgmentStateDto(
        is_current=False,
        required_documents=_documents(("terms_of_service", "1.0"), ("community_rules", "1.0")),
    )
    assert result.organizer_acknowledgment == AcknowledgmentStateDto(
        is_current=False,
        required_documents=_documents(
            ("terms_of_service", "1.0"), ("community_rules", "1.0"), ("organizer_terms", "1.0")
        ),
    )
    assert result.pending_consents == ()
    assert (result.is_commercial, result.created_at) == (False, account.created_at)
    assert unit_of_work.commits == 0


def test_a_provider_account_has_no_phone() -> None:
    accounts = AccountRepositoryFake(make_app_account())

    result = _run(accounts, identities=IdentityReaderStub(None, ("google",)))

    assert (result.phone, result.phone_verified, result.sign_in_methods) == (
        None,
        False,
        ("google",),
    )


def test_the_language_is_synced_and_committed_before_the_read() -> None:
    accounts = AccountRepositoryFake(make_app_account(effective_language=Language.RU))
    unit_of_work = UnitOfWorkSpy()
    legal_documents = LegalDocumentsStub()

    result = _run(
        accounts, unit_of_work=unit_of_work, legal_documents=legal_documents, request_language="kk"
    )

    assert result.settings.effective_language is Language.KK
    assert unit_of_work.commits == 1
    assert legal_documents.languages == ["kk"]


def test_acknowledgments_are_current_against_the_baselines() -> None:
    account = make_app_account()
    accepted_at = EFFECTIVE_AT
    accounts = AccountRepositoryFake(account)
    consents = ConsentRepositoryFake()
    for acknowledgment in (
        Acknowledgment(
            type=AcknowledgmentType.PARTICIPANT,
            documents=_documents(("terms_of_service", "1.1"), ("community_rules", "1.0")),
            accepted_at=accepted_at,
        ),
        Acknowledgment(
            type=AcknowledgmentType.ORGANIZER,
            documents=_documents(
                ("terms_of_service", "1.0"),
                ("community_rules", "1.0"),
                ("organizer_terms", "1.0"),
            ),
            accepted_at=accepted_at,
        ),
    ):
        consents.acknowledgments[(account.user_id, acknowledgment.type, "key")] = acknowledgment
    legal_documents = LegalDocumentsStub(
        current={"terms_of_service": "1.1"}, baselines={"terms_of_service": "1.1"}
    )

    result = _run(accounts, consents=consents, legal_documents=legal_documents)

    assert result.participant_acknowledgment.is_current is True
    assert result.organizer_acknowledgment.is_current is False
    assert result.organizer_acknowledgment.required_documents[0] == DocumentVersion(
        document_type="terms_of_service", version="1.1"
    )


def test_pending_consents_use_the_latest_c1_record_and_the_localized_current_version() -> None:
    account = make_app_account()
    accounts = AccountRepositoryFake(account)
    consents = ConsentRepositoryFake(
        _c1_record(account.user_id, "1.0"), _c1_record(account.user_id, "1.1", 5)
    )
    legal_documents = LegalDocumentsStub(
        current={"privacy_policy": "1.2", "terms_of_service": "1.1"},
        baselines={"privacy_policy": "1.2", "terms_of_service": "1.1"},
    )

    result = _run(
        accounts, consents=consents, legal_documents=legal_documents, request_language="en"
    )

    assert [
        (item.consent_type, item.document, item.title, item.effective_at)
        for item in result.pending_consents
    ] == [
        (
            ConsentType.C1,
            DocumentVersion(document_type="privacy_policy", version="1.2"),
            "privacy_policy (en)",
            EFFECTIVE_AT,
        )
    ]


@pytest.mark.parametrize("missing_row", [True, False])
def test_an_account_without_an_app_profile_is_a_defect(missing_row: bool) -> None:
    account = make_app_account(display_name=None)
    accounts = AccountRepositoryFake(None if missing_row else account)
    use_case = GetCurrentUserUseCase(
        accounts,
        ConsentRepositoryFake(),
        IdentityReaderStub(PHONE, ("phone",)),
        LegalDocumentsStub(),
        UnitOfWorkSpy(),
    )

    with pytest.raises(AppAccountMissingError):
        asyncio.run(use_case.execute(account.user_id, "ru"))


def test_the_avatar_is_the_ready_visible_image_or_null() -> None:
    from uuid import uuid4

    from app.common.contracts.media import MediaImageValue
    from tests.users.fakes import MediaReaderFake

    media_id = uuid4()
    image = MediaImageValue(media_id, "https://cdn.example.test/a.jpg", "alt", 40, 30)
    account = make_app_account(avatar_media_id=media_id)

    shown = _run(AccountRepositoryFake(account), media=MediaReaderFake(image))
    hidden = _run(AccountRepositoryFake(account), media=MediaReaderFake())
    unset = _run(AccountRepositoryFake(make_app_account()), media=MediaReaderFake(image))

    assert shown.avatar == image
    assert hidden.avatar is None and unset.avatar is None
