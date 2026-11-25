"""Phone verification and account link use cases with in-memory doubles (story 2-7).

`RequestPhoneVerificationCodeUseCase`, `VerifyPhoneUseCase` and `ConfirmAccountLinkUseCase`;
the stack-level matrix is in `tests/auth/integration/test_phone_verification_api_integration.py`.
"""

import asyncio
import functools
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.account_merge import AccountMergeNotAllowed
from app.common.contracts.people import PersonRefValue
from app.common.contracts.sessions import IssuedTokens, SessionDevice
from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.modules.auth.application.dto import PhoneLinkRequiredDto, PhoneVerifiedDto
from app.modules.auth.application.sms_code_sender import SmsCodeSender
from app.modules.auth.application.use_cases.confirm_account_link import ConfirmAccountLinkUseCase
from app.modules.auth.application.use_cases.request_phone_verification_code import (
    RequestPhoneVerificationCodeUseCase,
)
from app.modules.auth.application.use_cases.verify_phone import VerifyPhoneUseCase
from app.modules.auth.domain.account_link import LINK_TOKEN_TTL, PendingAccountLink
from app.modules.auth.domain.exceptions import (
    AccountDeletionPendingError,
    AccountLinkNotAllowedError,
    LinkTokenInvalidError,
    OtpRequestNotFoundError,
    PhoneAlreadyVerifiedError,
)
from app.modules.auth.domain.otp import (
    OtpAttemptDecision,
    OtpLimitDecision,
    OtpPurpose,
    OtpRecord,
    decide_code_attempt,
)
from app.modules.auth.infrastructure.otp_codes import HmacOtpCodeHasher
from app.modules.auth.infrastructure.registration_tokens import OpaqueLinkTokenService
from tests.auth.fakes import (
    AccountReaderStub,
    ConsentReaderStub,
    InMemoryAuthRepository,
    OutboxSpy,
    UnitOfWorkSpy,
    account,
)

NOW = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
PHONE = "+77010000042"
CODE = "123456"
INSTANCE = "synthetic-instance-0001"
HASHER = HmacOtpCodeHasher("synthetic-unit-otp-key")
DEVICE = SessionDevice(platform="android", device_label="Pixel 9", app_version="1.4.0")
LINK_LOGGER = "app.modules.auth.application.use_cases.confirm_account_link"


def run_async[**P](test: Callable[P, Awaitable[None]]) -> Callable[P, None]:
    @functools.wraps(test)
    def runner(*args: P.args, **kwargs: P.kwargs) -> None:
        asyncio.run(test(*args, **kwargs))  # type: ignore[arg-type]

    return runner


@dataclass
class OtpStoreStub:
    records: dict[UUID, OtpRecord] = field(default_factory=dict)
    reserved: list[OtpRecord] = field(default_factory=list)

    def add(self, *, purpose: OtpPurpose, user_id: UUID | None) -> OtpRecord:
        record = OtpRecord(
            otp_request_id=uuid4(),
            purpose=purpose,
            phone=PHONE,
            user_id=user_id,
            code_hash=HASHER.hash(CODE),
            attempts_left=3,
            sent_at=NOW,
        )
        self.records[record.otp_request_id] = record
        return record

    async def reserve_code_request(
        self, record: OtpRecord, *, client_instance: str, now: datetime
    ) -> OtpLimitDecision:
        self.reserved.append(record)
        self.records[record.otp_request_id] = record
        return OtpLimitDecision(None)

    async def delete_code(self, otp_request_id: UUID) -> None:
        self.records.pop(otp_request_id, None)

    async def attempt_code(
        self,
        otp_request_id: UUID,
        *,
        purpose: OtpPurpose,
        code_matches: Callable[[str], bool],
        now: datetime,
        owner: UUID | None = None,
    ) -> OtpAttemptDecision:
        decision = decide_code_attempt(
            self.records.get(otp_request_id),
            purpose=purpose,
            code_matches=code_matches,
            now=now,
            owner=owner,
        )
        if decision.deletes_record:
            self.records.pop(otp_request_id, None)
        elif decision.replacement is not None:
            self.records[otp_request_id] = decision.replacement
        return decision


class SmsSpy:
    def __init__(self, *, fail: bool = False) -> None:
        self.sent: list[SmsMessage] = []
        self.fail = fail

    async def send(self, message: SmsMessage) -> SmsReceipt:
        if self.fail:
            raise DependencyUnavailableError("sms")
        self.sent.append(message)
        return SmsReceipt(message_id="synthetic")


@dataclass
class LinkStoreSpy:
    saved: dict[str, PendingAccountLink] = field(default_factory=dict)

    async def save(self, token_hash: str, link: PendingAccountLink, *, now: datetime) -> None:
        self.saved[token_hash] = link

    async def take(self, token_hash: str) -> PendingAccountLink | None:
        return self.saved.pop(token_hash, None)


class PersonReaderStub:
    def __init__(self, *people: PersonRefValue) -> None:
        self.people = {person.user_id: person for person in people}

    async def get_person_refs(self, user_ids: Any) -> dict[UUID, PersonRefValue]:
        return {user_id: self.people[user_id] for user_id in user_ids if user_id in self.people}

    async def search_by_display_name(self, query: str, offset: int, limit: int) -> Any:
        raise NotImplementedError


class MergeSpy:
    def __init__(
        self,
        *,
        refuse: bool = False,
        fail: bool = False,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        self.refuse = refuse
        self.fail = fail
        self.on_close = on_close
        self.closed: list[tuple[UUID, UUID]] = []

    async def close_provisional_account(
        self, session: Any, user_id: UUID, merged_into_user_id: UUID
    ) -> None:
        if self.on_close is not None:
            # Another transaction changed A just before the merge took the users rows.
            self.on_close()
        if self.refuse:
            raise AccountMergeNotAllowed()
        if self.fail:
            raise RuntimeError("synthetic merge defect")
        self.closed.append((user_id, merged_into_user_id))


class SessionServiceSpy:
    def __init__(self, accounts: AccountReaderStub) -> None:
        self._accounts = accounts
        self.issued: list[tuple[UUID, SessionDevice]] = []
        self.revoked: list[tuple[UUID, str]] = []

    async def issue_session(self, session: Any, user_id: UUID, device: SessionDevice) -> Any:
        summary = self._accounts.accounts[user_id]
        self.issued.append((user_id, device))
        scope = "account_restricted" if summary.status in ("suspended", "banned") else "full"
        return IssuedTokens(
            access_token="synthetic-access",
            refresh_token="synthetic-refresh",
            access_expires_at=NOW + timedelta(minutes=15),
            refresh_expires_at=NOW + timedelta(days=30),
            session_scope=scope,  # type: ignore[arg-type]
        )

    async def revoke_all_sessions(self, session: Any, user_id: UUID, reason: str) -> int:
        self.revoked.append((user_id, reason))
        return 1


def person(user_id: UUID, name: str = "Aigerim") -> PersonRefValue:
    return PersonRefValue(
        user_id=user_id, display_name=name, avatar=None, is_deleted=False, is_commercial=False
    )


class ScriptedBindRepository(InMemoryAuthRepository):
    """`bind_phone_identity` answers False while `races` has entries; each entry is what the
    winning concurrent transaction did first."""

    def __init__(self) -> None:
        super().__init__()
        self.races: list[Callable[[], None]] = []
        self.binds = 0

    async def bind_phone_identity(
        self, *, user_id: UUID, phone: str, verified_at: datetime
    ) -> bool:
        self.binds += 1
        if self.races:
            self.races.pop(0)()
            return False
        return await super().bind_phone_identity(
            user_id=user_id, phone=phone, verified_at=verified_at
        )


class Harness:
    def __init__(
        self,
        *accounts: Any,
        merge: MergeSpy | None = None,
        sms: SmsSpy | None = None,
        repository: InMemoryAuthRepository | None = None,
    ) -> None:
        self.caller = uuid4()
        self.owner = uuid4()
        self.otp = OtpStoreStub()
        self.sms = sms or SmsSpy()
        self.repository = repository or InMemoryAuthRepository()
        self.accounts = AccountReaderStub(account(self.caller), *accounts)
        self.people = PersonReaderStub(person(self.owner))
        self.outbox = OutboxSpy()
        self.links = LinkStoreSpy()
        self.tokens = OpaqueLinkTokenService()
        self.merge = merge or MergeSpy()
        self.sessions = SessionServiceSpy(self.accounts)
        self.unit_of_work = UnitOfWorkSpy()

    def bind(self, user_id: UUID, provider: str, subject: str) -> None:
        self.repository.identities[(provider, subject)] = (user_id, None, NOW)

    def request(self) -> RequestPhoneVerificationCodeUseCase:
        sender = SmsCodeSender(
            self.otp,
            HASHER,
            self.sms,
            code_generator=lambda: CODE,
            dev_otp_code=None,
            autofill_domain="",
            android_app_hash="",
            clock=lambda: NOW,
        )
        return RequestPhoneVerificationCodeUseCase(self.repository, sender)

    def verify(self) -> VerifyPhoneUseCase:
        return VerifyPhoneUseCase(
            self.otp,
            HASHER,
            self.repository,
            self.accounts,
            self.people,
            self.outbox,
            self.links,
            self.tokens,
            self.unit_of_work,
            clock=lambda: NOW,
        )

    def confirm(self, *, now: datetime = NOW) -> ConfirmAccountLinkUseCase:
        return ConfirmAccountLinkUseCase(
            self.repository,
            self.accounts,
            self.merge,
            ConsentReaderStub(),
            self.sessions,
            object(),  # type: ignore[arg-type]
            self.outbox,
            self.links,
            self.tokens,
            self.unit_of_work,
            clock=lambda: now,
        )

    def issue_link(self, *, from_user_id: UUID | None = None) -> str:
        token = self.tokens.generate()
        self.links.saved[self.tokens.hash(token)] = PendingAccountLink(
            from_user_id=from_user_id or self.caller,
            to_user_id=self.owner,
            phone=PHONE,
            issued_at=NOW,
        )
        return token


# --- request code ----------------------------------------------------------------------------


@run_async
async def test_a_code_request_sends_a_verify_phone_code_bound_to_the_caller() -> None:
    harness = Harness()

    result = await harness.request().execute(harness.caller, PHONE, INSTANCE)

    (record,) = harness.otp.reserved
    assert (record.purpose, record.user_id, record.phone) == (
        OtpPurpose.VERIFY_PHONE,
        harness.caller,
        PHONE,
    )
    assert result.otp_request_id == record.otp_request_id
    assert [message.phone_number for message in harness.sms.sent] == [PHONE]


@run_async
async def test_a_code_request_of_an_account_with_a_phone_is_refused_without_an_sms() -> None:
    harness = Harness()
    harness.bind(harness.caller, "phone", "+77010000099")

    with pytest.raises(PhoneAlreadyVerifiedError):
        await harness.request().execute(harness.caller, PHONE, INSTANCE)

    assert harness.otp.reserved == []
    assert harness.sms.sent == []


# --- verify ----------------------------------------------------------------------------------


@run_async
async def test_a_free_phone_is_bound_to_the_caller_and_emits_phone_verified() -> None:
    harness = Harness()
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)

    result = await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert result == PhoneVerifiedDto(phone_verified_at=NOW)
    assert harness.repository.identities[("phone", PHONE)][0] == harness.caller
    (event,) = harness.outbox.events
    assert event.name == "auth.phone.verified"
    assert event.payload == {"user_id": harness.caller, "verified_at": NOW}
    assert harness.unit_of_work.commits == 1


@run_async
async def test_a_phone_of_a_deleted_account_is_stale_and_is_bound_to_the_caller() -> None:
    deleted = uuid4()
    harness = Harness(account(deleted, status="deleted"))
    harness.bind(deleted, "phone", PHONE)
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)

    result = await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert isinstance(result, PhoneVerifiedDto)
    assert harness.repository.identities[("phone", PHONE)][0] == harness.caller


@run_async
async def test_an_owned_phone_returns_a_link_token_and_changes_nothing() -> None:
    harness = Harness()
    harness.accounts.accounts[harness.owner] = account(harness.owner)
    harness.bind(harness.owner, "phone", PHONE)
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)

    result = await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert isinstance(result, PhoneLinkRequiredDto)
    assert result.existing_account == person(harness.owner)
    assert result.link_expires_at == NOW + LINK_TOKEN_TTL
    assert harness.links.saved == {
        harness.tokens.hash(result.link_token): PendingAccountLink(
            from_user_id=harness.caller, to_user_id=harness.owner, phone=PHONE, issued_at=NOW
        )
    }
    assert harness.repository.identities[("phone", PHONE)][0] == harness.owner
    assert harness.outbox.events == []


@run_async
async def test_a_sign_in_code_or_another_users_code_is_not_found_and_keeps_its_attempts() -> None:
    harness = Harness()
    sign_in = harness.otp.add(purpose=OtpPurpose.SIGN_IN, user_id=None)
    foreign = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=uuid4())

    for record in (sign_in, foreign):
        with pytest.raises(OtpRequestNotFoundError):
            await harness.verify().execute(harness.caller, record.otp_request_id, CODE)
        assert harness.otp.records[record.otp_request_id] == record


@run_async
async def test_verify_on_an_account_with_a_phone_is_refused_before_the_code_is_spent() -> None:
    harness = Harness()
    harness.bind(harness.caller, "phone", "+77010000099")
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)

    with pytest.raises(PhoneAlreadyVerifiedError):
        await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert record.otp_request_id in harness.otp.records


# --- confirm link ----------------------------------------------------------------------------


def _link_ready(harness: Harness, *, owner_status: str = "active") -> str:
    harness.accounts.accounts[harness.owner] = account(harness.owner, status=owner_status)
    harness.bind(harness.owner, "phone", PHONE)
    harness.bind(harness.caller, "google", "synthetic-google-sub")
    return harness.issue_link()


@run_async
async def test_confirm_moves_the_identity_closes_the_account_and_signs_in_to_a() -> None:
    harness = Harness()
    token = _link_ready(harness)

    result = await harness.confirm().execute(harness.caller, token, DEVICE)

    assert result.user_id == harness.owner
    assert result.account_restriction is None
    assert harness.repository.identities[("google", "synthetic-google-sub")][0] == harness.owner
    assert harness.merge.closed == [(harness.caller, harness.owner)]
    assert harness.sessions.revoked == [(harness.caller, "account_linked")]
    assert harness.sessions.issued == [(harness.owner, DEVICE)]
    (event,) = harness.outbox.events
    assert event.name == "auth.identity.linked"
    assert event.payload == {
        "user_id": harness.owner,
        "provider": "google",
        "from_user_id": harness.caller,
        "linked_at": NOW,
    }
    assert harness.links.saved == {}
    assert harness.unit_of_work.commits == 1


@run_async
async def test_confirm_into_a_banned_account_gives_a_restricted_session() -> None:
    harness = Harness()
    token = _link_ready(harness, owner_status="banned")

    result = await harness.confirm().execute(harness.caller, token, DEVICE)

    assert result.session_scope.value == "account_restricted"
    assert result.account_restriction is not None
    assert result.account_restriction.status == "banned"


@run_async
async def test_an_unknown_used_or_expired_link_token_is_invalid() -> None:
    harness = Harness()
    token = _link_ready(harness)

    with pytest.raises(LinkTokenInvalidError):
        await harness.confirm().execute(harness.caller, "unknown-" + "x" * 40, DEVICE)
    with pytest.raises(LinkTokenInvalidError):
        await harness.confirm(now=NOW + LINK_TOKEN_TTL).execute(harness.caller, token, DEVICE)
    with pytest.raises(LinkTokenInvalidError):
        await harness.confirm().execute(harness.caller, token, DEVICE)  # spent by the GETDEL

    assert harness.merge.closed == []


@run_async
async def test_a_foreign_link_token_is_invalid_spent_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()
    _link_ready(harness)
    token = harness.issue_link(from_user_id=uuid4())

    with caplog.at_level(logging.WARNING, logger=LINK_LOGGER):
        with pytest.raises(LinkTokenInvalidError):
            await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.tokens.hash(token) not in harness.links.saved
    assert any(record.levelno == logging.WARNING for record in caplog.records)
    assert token not in caplog.text


@run_async
async def test_a_target_with_the_same_provider_is_not_allowed_and_nothing_changes() -> None:
    harness = Harness()
    token = _link_ready(harness)
    harness.bind(harness.owner, "google", "synthetic-other-google-sub")

    with pytest.raises(AccountLinkNotAllowedError):
        await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.repository.identities[("google", "synthetic-google-sub")][0] == harness.caller
    assert (harness.merge.closed, harness.sessions.revoked, harness.sessions.issued) == ([], [], [])
    assert harness.unit_of_work.rollbacks == 1


@run_async
async def test_a_deletion_pending_target_is_refused() -> None:
    harness = Harness()
    token = _link_ready(harness, owner_status="deletion_requested")

    with pytest.raises(AccountDeletionPendingError):
        await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.merge.closed == []


@pytest.mark.parametrize("case", ["owner_deleted", "phone_moved", "caller_has_phone"])
@run_async
async def test_a_link_whose_premise_changed_is_not_allowed(case: str) -> None:
    harness = Harness()
    token = _link_ready(harness)
    if case == "owner_deleted":
        harness.accounts.accounts[harness.owner] = account(harness.owner, status="deleted")
    elif case == "phone_moved":
        del harness.repository.identities[("phone", PHONE)]
    else:
        harness.bind(harness.caller, "phone", "+77010000099")

    with pytest.raises(AccountLinkNotAllowedError):
        await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.merge.closed == []


@run_async
async def test_a_refused_merge_is_account_link_not_allowed() -> None:
    harness = Harness(merge=MergeSpy(refuse=True))
    token = _link_ready(harness)

    with pytest.raises(AccountLinkNotAllowedError):
        await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.unit_of_work.rollbacks == 1
    assert harness.sessions.revoked == []


@run_async
async def test_a_merge_failure_rolls_back_logs_an_error_and_spends_the_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness(merge=MergeSpy(fail=True))
    token = _link_ready(harness)

    with caplog.at_level(logging.ERROR, logger=LINK_LOGGER):
        with pytest.raises(RuntimeError):
            await harness.confirm().execute(harness.caller, token, DEVICE)

    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)
    assert harness.links.saved == {}
    assert "account_link_failed" in caplog.text


# --- review follow-ups -----------------------------------------------------------------------

SENDER_LOGGER = "app.modules.auth.application.sms_code_sender"


@run_async
async def test_an_undelivered_verification_code_is_deleted_and_logged_with_its_purpose(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness(sms=SmsSpy(fail=True))

    with caplog.at_level(logging.WARNING, logger=SENDER_LOGGER):
        with pytest.raises(Exception) as raised:
            await harness.request().execute(harness.caller, PHONE, INSTANCE)

    assert getattr(raised.value, "code", None) == "OTP_DELIVERY_FAILED"
    assert harness.otp.records == {}
    assert "sms_code_delivery_failed" in caplog.text
    assert "purpose=verify_phone" in caplog.text
    assert PHONE not in caplog.text


@pytest.mark.parametrize("name", [None, "", "x" * 41])
@run_async
async def test_an_owner_without_a_presentable_person_reference_is_503_before_anything_is_stored(
    name: str | None,
) -> None:
    harness = Harness()
    harness.accounts.accounts[harness.owner] = account(harness.owner)
    harness.bind(harness.owner, "phone", PHONE)
    harness.people.people = {} if name is None else {harness.owner: person(harness.owner, name)}
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)

    with pytest.raises(InvalidDependencyStateError):
        await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert harness.links.saved == {}
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


@run_async
async def test_a_deleted_owner_reference_needs_no_display_name() -> None:
    harness = Harness()
    harness.accounts.accounts[harness.owner] = account(harness.owner, status="deletion_requested")
    harness.bind(harness.owner, "phone", PHONE)
    harness.people.people[harness.owner] = PersonRefValue(
        user_id=harness.owner, display_name="", avatar=None, is_deleted=True, is_commercial=False
    )
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)

    result = await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert isinstance(result, PhoneLinkRequiredDto)


@run_async
async def test_verify_and_confirm_take_the_same_identity_change_lock_of_the_caller() -> None:
    harness = Harness()
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)
    await harness.verify().execute(harness.caller, record.otp_request_id, CODE)
    other = Harness()
    token = _link_ready(other)
    await other.confirm().execute(other.caller, token, DEVICE)

    assert harness.repository.identity_change_locks == [harness.caller]
    assert other.repository.identity_change_locks == [other.caller]
    # Confirm takes it before the identity rows.
    assert other.repository.locked_users == sorted([other.caller, other.owner])


def _racing_harness() -> tuple[Harness, ScriptedBindRepository, OtpRecord]:
    repository = ScriptedBindRepository()
    harness = Harness(repository=repository)
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)
    return harness, repository, record


@run_async
async def test_a_lost_bind_because_the_caller_got_a_phone_is_phone_already_verified() -> None:
    harness, repository, record = _racing_harness()
    repository.races.append(lambda: harness.bind(harness.caller, "phone", "+77010000099"))

    with pytest.raises(PhoneAlreadyVerifiedError):
        await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert repository.binds == 1


@run_async
async def test_a_lost_bind_to_a_live_owner_needs_link_confirmation() -> None:
    harness, repository, record = _racing_harness()
    harness.accounts.accounts[harness.owner] = account(harness.owner)
    repository.races.append(lambda: harness.bind(harness.owner, "phone", PHONE))

    result = await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert isinstance(result, PhoneLinkRequiredDto)
    assert result.existing_account.user_id == harness.owner


@run_async
async def test_a_lost_bind_to_a_stale_owner_is_retried_once_and_binds() -> None:
    harness, repository, record = _racing_harness()
    stale = uuid4()
    harness.accounts.accounts[stale] = account(stale, status="deleted")
    repository.races.append(lambda: harness.bind(stale, "phone", PHONE))

    result = await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert isinstance(result, PhoneVerifiedDto)
    assert repository.binds == 2
    assert harness.repository.identities[("phone", PHONE)][0] == harness.caller


@run_async
async def test_a_bind_that_fails_again_after_the_retry_is_dependency_unavailable() -> None:
    harness, repository, record = _racing_harness()
    repository.races.extend([lambda: None, lambda: None])

    with pytest.raises(InvalidDependencyStateError):
        await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert repository.binds == 2
    assert harness.outbox.events == []


@run_async
async def test_a_caller_with_apple_and_google_moves_both_and_emits_two_events() -> None:
    harness = Harness()
    token = _link_ready(harness)
    harness.bind(harness.caller, "apple", "synthetic-apple-sub")

    await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.repository.identities[("apple", "synthetic-apple-sub")][0] == harness.owner
    assert harness.repository.identities[("google", "synthetic-google-sub")][0] == harness.owner
    assert [(e.name, e.payload["provider"]) for e in harness.outbox.events] == [
        ("auth.identity.linked", "apple"),
        ("auth.identity.linked", "google"),
    ]


@run_async
async def test_confirm_into_a_suspended_account_gives_a_restricted_session() -> None:
    harness = Harness()
    token = _link_ready(harness, owner_status="suspended")

    result = await harness.confirm().execute(harness.caller, token, DEVICE)

    assert result.session_scope.value == "account_restricted"
    assert result.account_restriction is not None
    assert result.account_restriction.status == "suspended"


@run_async
async def test_the_session_uses_the_status_of_a_read_after_the_users_rows_are_locked() -> None:
    harness = Harness()
    token = _link_ready(harness)
    harness.merge.on_close = lambda: harness.accounts.accounts.update(
        {harness.owner: account(harness.owner, status="banned")}
    )

    result = await harness.confirm().execute(harness.caller, token, DEVICE)

    assert result.session_scope.value == "account_restricted"
    assert result.account_restriction is not None
    assert result.account_restriction.status == "banned"


@run_async
async def test_a_deletion_requested_after_the_first_read_is_refused_and_rolled_back() -> None:
    harness = Harness()
    token = _link_ready(harness)
    harness.merge.on_close = lambda: harness.accounts.accounts.update(
        {harness.owner: account(harness.owner, status="deletion_requested")}
    )

    with pytest.raises(AccountDeletionPendingError):
        await harness.confirm().execute(harness.caller, token, DEVICE)

    assert harness.sessions.issued == []
    assert harness.sessions.revoked == []
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


@run_async
async def test_a_stored_link_token_past_its_expiry_is_invalid_and_spent() -> None:
    harness = Harness()
    token = _link_ready(harness)

    with pytest.raises(LinkTokenInvalidError):
        await harness.confirm(now=NOW + LINK_TOKEN_TTL).execute(harness.caller, token, DEVICE)

    assert harness.links.saved == {}
    assert harness.merge.closed == []
