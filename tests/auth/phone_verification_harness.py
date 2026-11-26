"""In-memory doubles and the harness of the phone verification and account link use case
tests (story 2-7)."""

import asyncio
import functools
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.common.contracts.account_merge import AccountMergeNotAllowed
from app.common.contracts.people import PersonRefValue
from app.common.contracts.sessions import IssuedTokens, SessionDevice
from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.modules.auth.application.use_cases.confirm_account_link import ConfirmAccountLinkUseCase
from app.modules.auth.application.use_cases.request_phone_verification_code import (
    RequestPhoneVerificationCodeUseCase,
)
from app.modules.auth.application.use_cases.verify_phone import VerifyPhoneUseCase
from app.modules.auth.domain.rules.account_link import PendingAccountLink
from app.modules.auth.domain.rules.otp import (
    OtpAttemptDecision,
    OtpLimitDecision,
    OtpPurpose,
    OtpRecord,
    decide_code_attempt,
)
from app.modules.auth.infrastructure.integrations.hmac_otp_code_hasher import HmacOtpCodeHasher
from app.modules.auth.infrastructure.integrations.opaque_link_token_generator import (
    OpaqueLinkTokenGenerator,
)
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
        self.tokens = OpaqueLinkTokenGenerator()
        self.merge = merge or MergeSpy()
        self.sessions = SessionServiceSpy(self.accounts)
        self.unit_of_work = UnitOfWorkSpy()

    def bind(self, user_id: UUID, provider: str, subject: str) -> None:
        self.repository.identities[(provider, subject)] = (user_id, None, NOW)

    def request(self) -> RequestPhoneVerificationCodeUseCase:
        return RequestPhoneVerificationCodeUseCase(
            self.repository,
            self.otp,
            HASHER,
            self.sms,
            code_generator=lambda: CODE,
            dev_otp_code=None,
            autofill_domain="",
            android_app_hash="",
            clock=lambda: NOW,
        )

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
