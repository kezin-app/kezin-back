"""`VerifySmsCodeUseCase` with in-memory doubles (story 2-5)."""

import asyncio
import functools
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.authorization.restriction import SessionScope
from app.common.contracts.sessions import IssuedTokens, SessionDevice
from app.modules.auth.application.dto import RegistrationRequiredDto, SignedInDto
from app.modules.auth.application.use_cases.verify_sms_code import VerifySmsCodeUseCase
from app.modules.auth.domain.exceptions import (
    AccountDeletionPendingError,
    OtpCodeExpiredError,
    OtpCodeInvalidatedError,
    OtpCodeInvalidError,
    OtpRequestNotFoundError,
)
from app.modules.auth.domain.rules.otp import (
    OTP_TTL,
    OtpAttemptDecision,
    OtpPurpose,
    OtpRecord,
    decide_code_attempt,
)
from app.modules.auth.domain.rules.registration import REGISTRATION_TOKEN_TTL, PendingRegistration
from app.modules.auth.infrastructure.integrations.hmac_otp_code_hasher import HmacOtpCodeHasher
from app.modules.auth.infrastructure.integrations.opaque_registration_token_generator import (
    OpaqueRegistrationTokenGenerator,
)
from tests.auth.fakes import (
    AccountReaderStub,
    ConsentReaderStub,
    InMemoryAuthRepository,
    UnitOfWorkSpy,
    account,
)

NOW = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
PHONE = "+77010000042"
CODE = "123456"
HASHER = HmacOtpCodeHasher("synthetic-unit-otp-key")
DEVICE = SessionDevice(platform="ios", device_label="iPhone 15", app_version="1.0.0")


def run_async[**P](test: Callable[P, Awaitable[None]]) -> Callable[P, None]:
    @functools.wraps(test)
    def runner(*args: P.args, **kwargs: P.kwargs) -> None:
        asyncio.run(test(*args, **kwargs))  # type: ignore[arg-type]

    return runner


class InMemoryOtpStore:
    def __init__(self) -> None:
        self.records: dict[UUID, OtpRecord] = {}

    def add(self, *, sent_at: datetime = NOW, attempts_left: int = 3) -> OtpRecord:
        record = OtpRecord(
            otp_request_id=uuid4(),
            purpose=OtpPurpose.SIGN_IN,
            phone=PHONE,
            user_id=None,
            code_hash=HASHER.hash(CODE),
            attempts_left=attempts_left,
            sent_at=sent_at,
        )
        self.records[record.otp_request_id] = record
        return record

    async def attempt_code(
        self,
        otp_request_id: UUID,
        *,
        purpose: OtpPurpose,
        code_matches: Callable[[str], bool],
        now: datetime,
    ) -> OtpAttemptDecision:
        decision = decide_code_attempt(
            self.records.get(otp_request_id), purpose=purpose, code_matches=code_matches, now=now
        )
        if decision.deletes_record:
            self.records.pop(otp_request_id, None)
        elif decision.replacement is not None:
            self.records[otp_request_id] = decision.replacement
        return decision


@dataclass
class RegistrationStoreSpy:
    saved: dict[str, PendingRegistration] = field(default_factory=dict)

    async def save(
        self, token_hash: str, registration: PendingRegistration, *, now: datetime
    ) -> None:
        self.saved[token_hash] = registration

    async def take(self, token_hash: str) -> PendingRegistration | None:
        return self.saved.pop(token_hash, None)


class SessionServiceSpy:
    def __init__(self, accounts: AccountReaderStub) -> None:
        self._accounts = accounts
        self.issued: list[tuple[UUID, SessionDevice]] = []

    async def issue_session(self, session: Any, user_id: UUID, device: SessionDevice) -> Any:
        summary = self._accounts.accounts[user_id]
        if summary.status == "deletion_requested":
            raise AccountDeletionPendingError(deletion_due_on=summary.deletion_due_on)
        self.issued.append((user_id, device))
        scope = "account_restricted" if summary.status in ("suspended", "banned") else "full"
        return IssuedTokens(
            access_token="synthetic-access",
            refresh_token="synthetic-refresh",
            access_expires_at=NOW + timedelta(minutes=15),
            refresh_expires_at=NOW + timedelta(days=30),
            session_scope=scope,  # type: ignore[arg-type]
        )

    async def revoke_all_sessions(self, *args: Any) -> int:
        raise NotImplementedError


class Harness:
    def __init__(self, *accounts: Any, pending_consents: bool = False) -> None:
        self.otp = InMemoryOtpStore()
        self.repository = InMemoryAuthRepository()
        self.accounts = AccountReaderStub(*accounts)
        self.consents = ConsentReaderStub(pending=pending_consents)
        self.sessions = SessionServiceSpy(self.accounts)
        self.registrations = RegistrationStoreSpy()
        self.tokens = OpaqueRegistrationTokenGenerator()
        self.unit_of_work = UnitOfWorkSpy()
        self.now = NOW

    def bind_phone(self, user_id: UUID) -> None:
        self.repository.identities[("phone", PHONE)] = (user_id, None, NOW)

    def use_case(self) -> VerifySmsCodeUseCase:
        return VerifySmsCodeUseCase(
            self.otp,
            HASHER,
            self.repository,  # type: ignore[arg-type]
            self.accounts,  # type: ignore[arg-type]
            self.consents,  # type: ignore[arg-type]
            self.sessions,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            self.registrations,
            self.tokens,
            self.unit_of_work,
            clock=lambda: self.now,
        )

    async def verify(self, record: OtpRecord, code: str = CODE) -> Any:
        return await self.use_case().execute(record.otp_request_id, code, DEVICE)


@run_async
async def test_a_known_number_signs_in_with_a_full_session() -> None:
    summary = account()
    harness = Harness(summary, pending_consents=True)
    harness.bind_phone(summary.user_id)
    record = harness.otp.add()

    result = await harness.verify(record)

    assert isinstance(result, SignedInDto)
    assert result.user_id == summary.user_id
    assert result.session_scope is SessionScope.FULL
    assert result.account_restriction is None
    assert result.consent_required is True
    assert result.tokens.refresh_token == "synthetic-refresh"
    assert harness.sessions.issued == [(summary.user_id, DEVICE)]
    assert harness.unit_of_work.commits == 1
    assert record.otp_request_id not in harness.otp.records
    assert harness.registrations.saved == {}


@run_async
async def test_a_banned_account_signs_in_to_a_restricted_session() -> None:
    case_id = uuid4()
    summary = account(status="banned", reason="spam", case_id=case_id)
    harness = Harness(summary)
    harness.bind_phone(summary.user_id)

    result = await harness.verify(harness.otp.add())

    assert isinstance(result, SignedInDto)
    assert result.session_scope is SessionScope.ACCOUNT_RESTRICTED
    assert result.account_restriction is not None
    assert result.account_restriction.status == "banned"
    assert result.account_restriction.status_reason_code == "spam"
    assert result.account_restriction.appeal_case_id == case_id


@run_async
async def test_a_deletion_pending_account_is_refused_after_the_code_is_consumed() -> None:
    summary = account(status="deletion_requested")
    harness = Harness(summary)
    harness.bind_phone(summary.user_id)
    record = harness.otp.add()

    with pytest.raises(AccountDeletionPendingError):
        await harness.verify(record)

    assert harness.unit_of_work.rollbacks == 1
    assert harness.unit_of_work.commits == 0
    assert record.otp_request_id not in harness.otp.records


@pytest.mark.parametrize("bound", ["none", "deleted", "missing_account"])
@run_async
async def test_an_unknown_number_gets_a_single_use_registration_token(bound: str) -> None:
    summary = account(status="deleted")
    harness = Harness(summary)
    if bound == "deleted":
        harness.bind_phone(summary.user_id)
    elif bound == "missing_account":
        harness.bind_phone(uuid4())

    result = await harness.verify(harness.otp.add())

    assert isinstance(result, RegistrationRequiredDto)
    assert result.identity_kind == "phone"
    assert 32 <= len(result.registration_token) <= 128
    assert result.registration_expires_at == NOW + REGISTRATION_TOKEN_TTL
    assert ("phone", PHONE) not in harness.repository.identities
    ((token_hash, stored),) = harness.registrations.saved.items()
    assert token_hash == harness.tokens.hash(result.registration_token)
    assert result.registration_token not in token_hash
    assert (stored.provider.value, stored.subject, stored.phone, stored.email) == (
        "phone",
        PHONE,
        PHONE,
        None,
    )
    assert stored.verified_at == NOW
    assert harness.sessions.issued == []


@run_async
async def test_a_wrong_code_returns_the_attempts_left_and_keeps_the_record() -> None:
    harness = Harness()
    record = harness.otp.add()

    with pytest.raises(OtpCodeInvalidError) as raised:
        await harness.verify(record, code="000001")

    assert raised.value.details["attempts_left"] == 2
    assert harness.otp.records[record.otp_request_id].attempts_left == 2
    assert harness.unit_of_work.commits == harness.unit_of_work.rollbacks == 0


@run_async
async def test_the_third_wrong_code_invalidates_and_a_correct_code_then_is_not_found() -> None:
    harness = Harness()
    record = harness.otp.add()
    for attempts_left in (2, 1):
        with pytest.raises(OtpCodeInvalidError) as raised:
            await harness.verify(record, code="000001")
        assert raised.value.details["attempts_left"] == attempts_left

    with pytest.raises(OtpCodeInvalidatedError):
        await harness.verify(record, code="000001")
    with pytest.raises(OtpRequestNotFoundError):
        await harness.verify(record)


@run_async
async def test_an_expired_code_is_refused_even_when_correct() -> None:
    harness = Harness()
    record = harness.otp.add(sent_at=NOW - OTP_TTL)

    with pytest.raises(OtpCodeExpiredError):
        await harness.verify(record)

    assert record.otp_request_id not in harness.otp.records


@run_async
async def test_a_used_code_is_not_found_the_second_time() -> None:
    harness = Harness()
    record = harness.otp.add()
    await harness.verify(record)

    with pytest.raises(OtpRequestNotFoundError):
        await harness.verify(record)


@run_async
async def test_a_database_failure_after_the_code_is_consumed_rolls_back_and_spends_the_code(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()
    record = harness.otp.add()

    async def broken(*_args: Any) -> UUID | None:
        raise ConnectionError("synthetic database failure")

    harness.repository.find_identity_user_id = broken  # type: ignore[method-assign]

    with pytest.raises(ConnectionError):
        await harness.verify(record)

    assert harness.unit_of_work.rollbacks == 1
    assert record.otp_request_id not in harness.otp.records
    assert any(
        record.levelname == "ERROR" and "sms_code_consumed_sign_in_failed" in record.getMessage()
        for record in caplog.records
    )
    assert PHONE not in caplog.text
    assert CODE not in caplog.text


@run_async
async def test_a_cancelled_request_rolls_back_without_an_error_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()
    record = harness.otp.add()

    async def cancelled(*_args: Any) -> UUID | None:
        raise asyncio.CancelledError()

    harness.repository.find_identity_user_id = cancelled  # type: ignore[method-assign]

    with pytest.raises(asyncio.CancelledError):
        await harness.verify(record)

    assert harness.unit_of_work.rollbacks == 1
    assert not any(r.levelname == "ERROR" for r in caplog.records)


@run_async
async def test_a_failing_rollback_still_raises_the_original_error_and_logs_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness()
    record = harness.otp.add()

    async def broken(*_args: Any) -> UUID | None:
        raise ConnectionError("synthetic database failure")

    async def failing_rollback() -> None:
        raise OSError("synthetic rollback failure")

    harness.repository.find_identity_user_id = broken  # type: ignore[method-assign]
    harness.unit_of_work.rollback = failing_rollback  # type: ignore[method-assign]

    with pytest.raises(ConnectionError):
        await harness.verify(record)

    errors = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert any("sms_code_consumed_sign_in_failed" in message for message in errors)
    assert any("sms_code_sign_in_rollback_failed" in message for message in errors)
