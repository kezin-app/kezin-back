import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.identity import (
    IdentityAlreadyBound,
    PendingIdentity,
    RegistrationTokenInvalid,
)
from app.common.contracts.legal_documents import LegalDocumentType
from app.common.contracts.sessions import IssuedTokens, SessionDevice
from app.common.contracts.text_screening import (
    ScreenedText,
    ScreeningResult,
    ScreeningVerdict,
)
from app.common.exceptions.base import ApplicationError
from app.modules.users.application.dto import RegisterUserCommand
from app.modules.users.application.use_cases.register_user import RegisterUserUseCase
from app.modules.users.domain.entities import (
    AgeReview,
    ConsentRecord,
    DocumentVersion,
    IdentityFlag,
    NewAppUser,
    NewConsentRecord,
    NewIdentityFlag,
)
from app.modules.users.domain.enums import (
    AgeReviewStatus,
    ConsentMethod,
    ConsentType,
    IdentityFlagReason,
)
from tests.users.fakes import DB_SESSION, OutboxSpy, UnitOfWorkSpy

NOW = datetime(2026, 11, 27, 6, 0, tzinfo=UTC)
CITY_ID = uuid4()
INACTIVE_CITY_ID = uuid4()
INTEREST_ID = uuid4()
TOKEN = "synthetic-registration-token-" + "x" * 20
ADULT = date(1995, 5, 17)
MINOR = date(2009, 5, 17)
HASH = "a" * 64
C1: tuple[LegalDocumentType, ...] = ("terms_of_service", "privacy_policy", "personal_data_consent")
DEVICE = SessionDevice(platform="android", device_label="Synthetic phone", app_version="1.0.0")


def _documents(*types: LegalDocumentType, version: str = "1.0") -> tuple[DocumentVersion, ...]:
    return tuple(DocumentVersion(document_type=t, version=version) for t in types)


def _command(**changes: Any) -> RegisterUserCommand:
    command = RegisterUserCommand(
        registration_token=TOKEN,
        c5_granted=False,
        documents=_documents(*C1),
        date_of_birth=ADULT,
        display_name="  Synthetic Name  ",
        interest_ids=(),
        city_id=CITY_ID,
        device=DEVICE,
        language="kk",
    )
    return replace(command, **changes)


class RegistrationRepositoryFake:
    def __init__(self) -> None:
        self.users: list[NewAppUser] = []
        self.records: list[ConsentRecord] = []

    async def insert_app_user(self, user: NewAppUser, now: datetime) -> UUID:
        self.users.append(user)
        return uuid4()

    async def insert_consent_record(
        self, user_id: UUID, record: NewConsentRecord, now: datetime
    ) -> ConsentRecord:
        stored = ConsentRecord(
            id=uuid4(),
            user_id=user_id,
            consent_type=record.consent_type,
            granted=record.granted,
            documents=record.documents,
            method=record.method,
            recorded_at=now,
        )
        self.records.append(stored)
        return stored


class IdentityFlagRepositoryFake:
    def __init__(self) -> None:
        self.flags: list[IdentityFlag] = []
        self.reviews: list[AgeReview] = []

    def add_flag(self, first_date_of_birth: date | None, *, until: datetime) -> IdentityFlag:
        flag = IdentityFlag(
            id=uuid4(),
            identity_hash=HASH,
            reason=IdentityFlagReason.UNDER_AGE_REGISTRATION,
            flagged_until=until,
            first_date_of_birth=first_date_of_birth,
            user_id=None,
            created_at=until - timedelta(days=30),
        )
        self.flags.append(flag)
        return flag

    async def get_active_flag(self, identity_hash: str, now: datetime) -> IdentityFlag | None:
        active = [
            f for f in self.flags if f.identity_hash == identity_hash and f.flagged_until > now
        ]
        return max(active, key=lambda flag: flag.flagged_until, default=None)

    async def insert_flag(self, flag: NewIdentityFlag, now: datetime) -> IdentityFlag:
        return self.add_flag(flag.first_date_of_birth, until=flag.flagged_until)

    async def insert_age_review(
        self, flag: IdentityFlag, attempted_date_of_birth: date, now: datetime
    ) -> AgeReview:
        review = AgeReview(
            id=uuid4(),
            flag_id=flag.id,
            identity_hash=flag.identity_hash,
            attempted_date_of_birth=attempted_date_of_birth,
            status=AgeReviewStatus.OPEN,
            created_at=now,
        )
        self.reviews.append(review)
        return review

    async def has_open_age_review(self, flag_id: UUID, attempted_date_of_birth: date) -> bool:
        return any(
            review.flag_id == flag_id
            and review.attempted_date_of_birth == attempted_date_of_birth
            and review.status is AgeReviewStatus.OPEN
            for review in self.reviews
        )

    async def delete_age_reviews_decided_before(self, cutoff: datetime) -> int:
        raise AssertionError("not used by registration")

    async def delete_unreviewed_flags_expired_by(self, now: datetime) -> int:
        raise AssertionError("not used by registration")


class IdentityServiceFake:
    def __init__(self) -> None:
        self.consumed = 0
        self.bound: list[tuple[UUID, PendingIdentity]] = []
        self.identity = PendingIdentity(
            provider="phone", identity_hash=HASH, phone_e164="+77010000000", email=None
        )
        self.is_token_valid = True
        self.is_already_bound = False

    async def consume_registration_token(self, session: object, token: str) -> PendingIdentity:
        self.consumed += 1
        if not self.is_token_valid:
            raise RegistrationTokenInvalid()
        return self.identity

    async def bind_identity(
        self, session: object, user_id: UUID, identity: PendingIdentity
    ) -> None:
        assert identity is self.identity
        if self.is_already_bound:
            raise IdentityAlreadyBound()
        self.bound.append((user_id, identity))


class SessionIssuerFake:
    def __init__(self) -> None:
        self.issued: list[tuple[UUID, SessionDevice]] = []
        self.failure: Exception | None = None

    async def issue_session(
        self, session: object, user_id: UUID, device: SessionDevice
    ) -> IssuedTokens:
        if self.failure is not None:
            raise self.failure
        self.issued.append((user_id, device))
        return IssuedTokens(
            access_token="synthetic-access",
            refresh_token="synthetic-refresh",
            access_expires_at=NOW + timedelta(minutes=15),
            refresh_expires_at=NOW + timedelta(days=30),
            session_scope="full",
        )

    async def revoke_all_sessions(self, session: object, user_id: UUID, reason: str) -> int:
        raise AssertionError("not used by registration")


class CatalogFake:
    def __init__(self) -> None:
        self.cities = {
            CITY_ID: CatalogItemValue(id=CITY_ID, name="City", slug="city", is_active=True),
            INACTIVE_CITY_ID: CatalogItemValue(
                id=INACTIVE_CITY_ID, name="Old", slug="old", is_active=False
            ),
        }
        self.categories = {
            INTEREST_ID: CatalogItemValue(
                id=INTEREST_ID, name="Hiking", slug="hiking", is_active=True
            )
        }

    async def get_cities(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {item_id: self.cities[item_id] for item_id in ids if item_id in self.cities}

    async def get_categories(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {item_id: self.categories[item_id] for item_id in ids if item_id in self.categories}


class LegalDocumentsFake:
    async def is_current(self, document_type: str, version: str) -> bool:
        return version == "1.0"


class ScreeningFake:
    def __init__(self) -> None:
        self.verdict = ScreeningVerdict.PASS
        self.screened: list[ScreenedText] = []

    async def screen(self, texts: Sequence[ScreenedText]) -> ScreeningResult:
        self.screened.extend(texts)
        return ScreeningResult(verdict=self.verdict, matches=(), rule_code="P19")


class Harness:
    def __init__(self) -> None:
        self.registrations = RegistrationRepositoryFake()
        self.flags = IdentityFlagRepositoryFake()
        self.identities = IdentityServiceFake()
        self.sessions = SessionIssuerFake()
        self.catalogs = CatalogFake()
        self.screening = ScreeningFake()
        self.outbox = OutboxSpy()
        self.unit_of_work = UnitOfWorkSpy()

    def register(self, command: RegisterUserCommand) -> Any:
        use_case = RegisterUserUseCase(
            self.registrations,
            self.flags,
            cast(Any, self.identities),
            cast(Any, self.sessions),
            cast(Any, self.catalogs),
            cast(Any, LegalDocumentsFake()),
            self.screening,
            self.outbox,
            DB_SESSION,
            self.unit_of_work,
            clock=lambda: NOW,
        )
        return asyncio.run(use_case.execute(command))

    def refused(self, command: RegisterUserCommand) -> ApplicationError:
        with pytest.raises(ApplicationError) as raised:
            self.register(command)
        return raised.value

    def event_names(self) -> list[str]:
        return [event.name for event in self.outbox.events]


def test_a_registration_creates_the_account_with_c1_and_signs_in() -> None:
    harness = Harness()

    result = harness.register(_command())

    (user,) = harness.registrations.users
    assert user == NewAppUser(
        display_name="Synthetic Name",
        date_of_birth=ADULT,
        city_id=CITY_ID,
        interest_ids=(),
        effective_language="kk",
    )
    (record,) = harness.registrations.records
    assert (record.consent_type, record.granted, record.method) == (
        ConsentType.C1,
        True,
        ConsentMethod.REGISTRATION,
    )
    assert record.documents == _documents(*C1)
    assert harness.identities.bound == [(result.user_id, harness.identities.identity)]
    assert harness.sessions.issued == [(result.user_id, DEVICE)]
    assert harness.event_names() == ["users.consent.changed", "users.user.registered"]
    registered = harness.outbox.events[-1].payload
    assert registered == {"user_id": result.user_id, "registered_at": NOW, "platform": "android"}
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (1, 0)
    assert harness.screening.screened == [ScreenedText(field="display_name", text="Synthetic Name")]


def test_c5_ticked_adds_its_own_record_and_event() -> None:
    harness = Harness()

    harness.register(_command(c5_granted=True, documents=_documents(*C1, "consent_c5_marketing")))

    assert [record.consent_type for record in harness.registrations.records] == [
        ConsentType.C1,
        ConsentType.C5,
    ]
    assert harness.registrations.records[1].documents == _documents("consent_c5_marketing")
    consent_events = [e.payload for e in harness.outbox.events if e.name == "users.consent.changed"]
    assert [payload["consent_type"] for payload in consent_events] == ["c1", "c5"]
    assert consent_events[1]["documents"] == [
        {"document_type": "consent_c5_marketing", "version": "1.0"}
    ]
    user_ids = {record.user_id for record in harness.registrations.records}
    assert [(p["user_id"], p["granted"], p["at"], p["method"]) for p in consent_events] == [
        (*user_ids, True, NOW, "registration"),
        (*user_ids, True, NOW, "registration"),
    ]


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"documents": _documents(*C1, "community_rules")}, "VALIDATION_FAILED"),
        ({"documents": _documents(*C1, "consent_c5_marketing")}, "VALIDATION_FAILED"),
        ({"documents": _documents("terms_of_service", "privacy_policy")}, "CONSENT_REQUIRED"),
        ({"c5_granted": True}, "CONSENT_REQUIRED"),
        (
            {
                "documents": _documents("terms_of_service", "personal_data_consent")
                + _documents("privacy_policy", version="0.9")
            },
            "DOCUMENT_VERSION_NOT_CURRENT",
        ),
        ({"display_name": " A "}, "INVALID_DISPLAY_NAME"),
        ({"city_id": uuid4()}, "CATALOG_ITEM_INVALID"),
        ({"city_id": INACTIVE_CITY_ID}, "CATALOG_ITEM_INVALID"),
        ({"interest_ids": (INTEREST_ID, uuid4())}, "CATALOG_ITEM_INVALID"),
    ],
)
def test_an_input_error_leaves_the_token_unspent(changes: dict[str, Any], code: str) -> None:
    harness = Harness()

    error = harness.refused(_command(**changes))

    assert error.code == code
    assert harness.identities.consumed == 0
    assert harness.registrations.users == []
    assert harness.unit_of_work.commits == 0


def test_a_missing_document_wins_over_an_old_version() -> None:
    harness = Harness()
    documents = _documents("terms_of_service") + _documents("privacy_policy", version="0.9")

    assert harness.refused(_command(documents=documents)).code == "CONSENT_REQUIRED"


def test_a_screened_name_is_not_allowed_with_the_rule() -> None:
    harness = Harness()
    harness.screening.verdict = ScreeningVerdict.CLEAR

    error = harness.refused(_command())

    assert error.code == "DISPLAY_NAME_NOT_ALLOWED"
    assert error.details["rule_reference"] == "P19"
    assert harness.identities.consumed == 0


def test_known_interests_are_stored() -> None:
    harness = Harness()

    harness.register(_command(interest_ids=(INTEREST_ID,)))

    assert harness.registrations.users[0].interest_ids == (INTEREST_ID,)


def test_a_spent_token_is_gone_and_writes_nothing() -> None:
    harness = Harness()
    harness.identities.is_token_valid = False

    error = harness.refused(_command())

    assert error.code == "REGISTRATION_TOKEN_INVALID"
    assert harness.registrations.users == []
    assert harness.outbox.events == []


def test_a_minor_is_flagged_for_30_days_and_refused() -> None:
    harness = Harness()

    error = harness.refused(_command(date_of_birth=MINOR))

    assert error.code == "UNDER_MINIMUM_AGE"
    (flag,) = harness.flags.flags
    assert (flag.identity_hash, flag.flagged_until, flag.first_date_of_birth) == (
        HASH,
        NOW + timedelta(days=30),
        MINOR,
    )
    assert harness.registrations.users == []
    assert harness.unit_of_work.commits == 1


def test_a_flagged_retry_with_another_date_queues_a_review_and_is_blocked() -> None:
    harness = Harness()
    flag = harness.flags.add_flag(MINOR, until=NOW + timedelta(days=12))

    error = harness.refused(_command(date_of_birth=ADULT))

    assert error.code == "REGISTRATION_BLOCKED"
    assert error.details == {"retry_at": flag.flagged_until}
    (review,) = harness.flags.reviews
    assert (review.flag_id, review.attempted_date_of_birth) == (flag.id, ADULT)
    assert harness.event_names() == ["users.age_review.queued"]
    assert harness.outbox.events[0].payload == {"review_id": review.id, "created_at": NOW}
    assert harness.unit_of_work.commits == 1
    assert harness.registrations.users == []


def test_a_flagged_retry_with_the_same_date_is_blocked_without_a_review() -> None:
    harness = Harness()
    harness.flags.add_flag(MINOR, until=NOW + timedelta(days=12))

    assert harness.refused(_command(date_of_birth=MINOR)).code == "REGISTRATION_BLOCKED"
    assert harness.flags.reviews == []
    assert harness.outbox.events == []
    assert len(harness.flags.flags) == 1


def test_a_flag_without_a_date_blocks_without_a_review() -> None:
    harness = Harness()
    harness.flags.add_flag(None, until=NOW + timedelta(days=12))

    assert harness.refused(_command()).code == "REGISTRATION_BLOCKED"
    assert harness.flags.reviews == []


def test_an_expired_flag_no_longer_blocks() -> None:
    harness = Harness()
    harness.flags.add_flag(MINOR, until=NOW)

    harness.register(_command())

    assert len(harness.registrations.users) == 1


def test_an_identity_bound_meanwhile_rolls_everything_back() -> None:
    harness = Harness()
    harness.identities.is_already_bound = True

    error = harness.refused(_command())

    assert error.code == "IDENTITY_ALREADY_REGISTERED"
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)
    assert harness.sessions.issued == []


def test_a_second_retry_with_a_date_already_under_open_review_queues_nothing() -> None:
    harness = Harness()
    flag = harness.flags.add_flag(MINOR, until=NOW + timedelta(days=12))
    harness.refused(_command(date_of_birth=ADULT))
    commits = harness.unit_of_work.commits

    error = harness.refused(_command(date_of_birth=ADULT))

    assert error.code == "REGISTRATION_BLOCKED"
    assert error.details == {"retry_at": flag.flagged_until}
    assert len(harness.flags.reviews) == 1
    assert harness.event_names() == ["users.age_review.queued"]
    assert harness.unit_of_work.commits == commits


def test_a_retry_with_a_new_different_date_still_queues_a_review() -> None:
    harness = Harness()
    harness.flags.add_flag(MINOR, until=NOW + timedelta(days=12))
    harness.refused(_command(date_of_birth=ADULT))

    assert harness.refused(_command(date_of_birth=date(1990, 1, 2))).code == "REGISTRATION_BLOCKED"

    assert [review.attempted_date_of_birth for review in harness.flags.reviews] == [
        ADULT,
        date(1990, 1, 2),
    ]
    assert harness.event_names() == ["users.age_review.queued", "users.age_review.queued"]


def test_an_unexpected_failure_rolls_back_and_is_logged_without_personal_data(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    harness = Harness()
    failure = RuntimeError("synthetic failure")
    harness.sessions.failure = failure

    with pytest.raises(RuntimeError) as raised:
        harness.register(_command())

    assert raised.value is failure
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)
    assert "registration_failed provider=phone error=RuntimeError" in caplog.text
    for secret in (TOKEN, ADULT.isoformat(), "+77010000000", HASH):
        assert secret not in caplog.text


def test_refusals_never_log_the_date_of_birth_the_token_or_the_phone(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    harness = Harness()

    harness.refused(_command(date_of_birth=MINOR))
    harness.refused(_command(date_of_birth=ADULT))

    assert "registration_refused reason=UNDER_MINIMUM_AGE provider=phone" in caplog.text
    assert "registration_refused reason=REGISTRATION_BLOCKED provider=phone" in caplog.text
    for secret in (TOKEN, MINOR.isoformat(), ADULT.isoformat(), "+77010000000", HASH, "0000000"):
        assert secret not in caplog.text
