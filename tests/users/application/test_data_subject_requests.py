"""The data-subject request use cases without infrastructure (admin foundation story 13-9)."""

import asyncio
from datetime import date, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.common.authorization.enums import StaffRole
from app.common.contracts.phone_challenge import (
    PhoneChallengeDeliveryFailed,
    PhoneChallengeExpired,
    PhoneChallengeNoPhone,
)
from app.modules.users.application.use_cases.create_data_subject_request import (
    CreateDataSubjectRequestUseCase,
)
from app.modules.users.application.use_cases.execute_data_subject_request import (
    ExecuteDataSubjectRequestUseCase,
)
from app.modules.users.application.use_cases.verify_data_subject_request import (
    VerifyDataSubjectRequestUseCase,
)
from app.modules.users.domain.entities import StaffRef
from app.modules.users.domain.enums import (
    DataExportSource,
    DataSubjectRequestKind,
    DataSubjectRequestStatus,
    ReceivedVia,
    UserRole,
)
from app.modules.users.domain.exceptions import (
    AdminDsrAlreadyOpenError,
    AdminDsrInvalidStateError,
    AdminDsrNotFoundError,
    AdminDsrNotVerifiedError,
    AdminDsrPhoneMissingError,
    AdminDsrVerificationExpiredError,
    OtpCodeInvalidError,
    OtpDeliveryFailedError,
    UserNotFoundError,
)
from tests.access_state import AccessStateStoreSpy
from tests.users.admin_fakes import (
    DB_SESSION,
    NOW,
    AdminUserRepositoryFake,
    AuditSpy,
    DataSubjectRequestRepositoryFake,
    PhoneChallengeFake,
    audit_context,
    make_request,
    principal,
)
from tests.users.fakes import (
    AccountDeletionRepositoryFake,
    AccountHoldRepositoryFake,
    ConsentRepositoryFake,
    DataExportRepositoryFake,
    OutboxSpy,
    SessionServiceSpy,
    UnitOfWorkSpy,
    WeekdayWorkingDayCalendarReader,
)


class Rig:
    def __init__(self) -> None:
        self.actor = principal(StaffRole.ADMIN)
        self.holds = AccountHoldRepositoryFake()
        self.requests = DataSubjectRequestRepositoryFake()
        self.challenges = PhoneChallengeFake()
        self.audit = AuditSpy()
        self.unit = UnitOfWorkSpy()
        self.outbox = OutboxSpy()
        self.exports = DataExportRepositoryFake()
        self.users = AdminUserRepositoryFake(
            staff={self.actor.user_id: StaffRef(self.actor.user_id, "Anna", UserRole.ADMIN)}
        )

    def create(self) -> CreateDataSubjectRequestUseCase:
        return CreateDataSubjectRequestUseCase(
            cast(Any, self.holds),
            cast(Any, self.requests),
            cast(Any, self.users),
            cast(Any, self.challenges),
            audit_context(self.audit),
            DB_SESSION,
            cast(Any, self.unit),
            clock=lambda: NOW,
        )

    def verify(self) -> VerifyDataSubjectRequestUseCase:
        return VerifyDataSubjectRequestUseCase(
            cast(Any, self.requests),
            cast(Any, self.users),
            cast(Any, self.challenges),
            audit_context(self.audit),
            DB_SESSION,
            cast(Any, self.unit),
            clock=lambda: NOW,
        )

    def execute(self) -> ExecuteDataSubjectRequestUseCase:
        return ExecuteDataSubjectRequestUseCase(
            cast(Any, self.holds),
            cast(Any, AccountDeletionRepositoryFake()),
            cast(Any, ConsentRepositoryFake()),
            cast(Any, self.exports),
            cast(Any, self.requests),
            cast(Any, self.users),
            cast(Any, WeekdayWorkingDayCalendarReader()),
            cast(Any, self.outbox),
            cast(Any, SessionServiceSpy()),
            AccessStateStoreSpy(),
            audit_context(self.audit),
            DB_SESSION,
            cast(Any, self.unit),
            clock=lambda: NOW,
        )

    def stored_request(self, **values: Any) -> Any:
        request = self.requests.add(make_request(created_by=self.actor.user_id, **values))
        return request


def _create(rig: Rig, user_id: UUID) -> Any:
    return asyncio.run(
        rig.create().execute(
            rig.actor,
            user_id,
            kind=DataSubjectRequestKind.DELETION,
            received_via=ReceivedVia.LETTER,
            received_at=NOW - timedelta(days=1),
            note="Letter 12",
        )
    )


def test_creating_a_request_sends_the_code_and_keeps_the_window_without_logging_it() -> None:
    rig = Rig()
    user_id = rig.holds.add_account()

    created = _create(rig, user_id)

    assert rig.challenges.sent == [user_id]
    request = created.request
    assert request.status is DataSubjectRequestStatus.AWAITING_VERIFICATION
    assert request.challenge_id == rig.challenges.challenge_id
    assert request.verification_expires_at == NOW + timedelta(minutes=30)
    assert created.created_by.display_name == "Anna"
    [entry] = rig.audit.actions
    assert (entry.action, entry.object_id) == ("users.data_subject_request.created", user_id)
    assert (rig.unit.commits, rig.unit.rollbacks) == (1, 0)


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        (PhoneChallengeNoPhone(), AdminDsrPhoneMissingError),
        (PhoneChallengeDeliveryFailed(), OtpDeliveryFailedError),
    ],
)
def test_a_code_that_cannot_be_sent_stores_nothing(
    failure: Exception, error: type[Exception]
) -> None:
    rig = Rig()
    user_id = rig.holds.add_account()
    rig.challenges.send_error = failure

    with pytest.raises(error):
        _create(rig, user_id)

    assert (rig.unit.commits, rig.unit.rollbacks) == (0, 1)
    assert rig.audit.actions == []


def test_a_second_open_request_and_a_staff_or_unknown_account_are_refused() -> None:
    rig = Rig()
    user_id = rig.holds.add_account()
    rig.requests.open_conflict = True

    with pytest.raises(AdminDsrAlreadyOpenError):
        _create(rig, user_id)
    with pytest.raises(UserNotFoundError):
        _create(rig, rig.holds.add_account(role=UserRole.MODERATOR))
    with pytest.raises(UserNotFoundError):
        _create(rig, uuid4())

    assert rig.challenges.sent == []


def _verify(rig: Rig, request: Any, code: str = "123456") -> Any:
    return asyncio.run(rig.verify().execute(rig.actor, request.user_id, request.id, code))


def test_a_correct_code_verifies_and_audits() -> None:
    rig = Rig()
    request = rig.stored_request()
    rig.challenges.outcomes = [True]

    verified = _verify(rig, request)

    assert verified.request.status is DataSubjectRequestStatus.VERIFIED
    assert rig.requests.requests[request.id].verified_at == NOW
    assert rig.challenges.verified == [(request.challenge_id, "123456")]
    assert [e.action for e in rig.audit.actions] == ["users.data_subject_request.verified"]


def test_a_wrong_code_is_counted_and_committed_before_the_error() -> None:
    rig = Rig()
    request = rig.stored_request()
    rig.challenges.outcomes = [False]

    with pytest.raises(OtpCodeInvalidError):
        _verify(rig, request)

    assert rig.requests.requests[request.id].failed_attempts == 1
    assert (
        rig.requests.requests[request.id].status is DataSubjectRequestStatus.AWAITING_VERIFICATION
    )
    assert (rig.unit.commits, rig.unit.rollbacks) == (1, 0)


def test_the_fifth_wrong_code_rejects_the_request() -> None:
    rig = Rig()
    request = rig.stored_request(failed_attempts=4)
    rig.challenges.outcomes = [False]

    with pytest.raises(OtpCodeInvalidError):
        _verify(rig, request)

    assert rig.requests.requests[request.id].status is DataSubjectRequestStatus.REJECTED
    assert rig.audit.actions == []


def test_an_expired_window_or_a_spent_challenge_rejects_with_gone() -> None:
    rig = Rig()
    late = rig.stored_request(expires_in=timedelta(seconds=-1))
    spent = rig.stored_request(kind=DataSubjectRequestKind.DELETION)
    rig.challenges.outcomes = [PhoneChallengeExpired()]

    with pytest.raises(AdminDsrVerificationExpiredError):
        _verify(rig, late)
    with pytest.raises(AdminDsrVerificationExpiredError):
        _verify(rig, spent)

    assert rig.requests.requests[late.id].status is DataSubjectRequestStatus.REJECTED
    assert rig.requests.requests[spent.id].status is DataSubjectRequestStatus.REJECTED
    assert rig.challenges.verified == [(spent.challenge_id, "123456")]
    assert rig.unit.commits == 2


def test_only_a_request_waiting_for_its_code_can_be_verified_and_it_must_exist() -> None:
    rig = Rig()
    done = rig.stored_request(status=DataSubjectRequestStatus.REJECTED)

    with pytest.raises(AdminDsrInvalidStateError):
        _verify(rig, done)
    with pytest.raises(AdminDsrNotFoundError):
        asyncio.run(rig.verify().execute(rig.actor, uuid4(), uuid4(), "123456"))
    with pytest.raises(AdminDsrNotFoundError):
        asyncio.run(rig.verify().execute(rig.actor, uuid4(), done.id, "123456"))


def test_executing_an_export_starts_a_staff_export_due_in_ten_working_days() -> None:
    rig = Rig()
    request = rig.stored_request(status=DataSubjectRequestStatus.VERIFIED)

    result = asyncio.run(rig.execute().execute(rig.actor, request.user_id, request.id))

    [export] = rig.exports.exports.values()
    assert (export.source, export.user_id) == (DataExportSource.STAFF, request.user_id)
    # 1 December 2026 is a Tuesday: ten working days later is Tuesday 15 December.
    assert export.due_on == date(2026, 12, 15)
    assert result.request.status is DataSubjectRequestStatus.EXECUTED
    assert (result.request.export_id, result.request.deletion_id) == (export.id, None)
    assert result.request.due_on == date(2026, 12, 15)
    assert [r.job_name for r in rig.outbox.job_requests] == ["users.build_data_export"]
    assert [e.name for e in rig.outbox.events] == ["users.export.requested"]
    assert [e.action for e in rig.audit.actions] == ["users.data_subject_request.executed"]
    assert [e.access_kind for e in rig.audit.accesses] == ["data_export"]
    assert (rig.unit.commits, rig.unit.rollbacks) == (1, 0)


def test_only_a_verified_request_is_executed() -> None:
    rig = Rig()
    waiting = rig.stored_request()
    executed = rig.stored_request(
        status=DataSubjectRequestStatus.EXECUTED, kind=DataSubjectRequestKind.DELETION
    )

    with pytest.raises(AdminDsrNotVerifiedError):
        asyncio.run(rig.execute().execute(rig.actor, waiting.user_id, waiting.id))
    with pytest.raises(AdminDsrInvalidStateError):
        asyncio.run(rig.execute().execute(rig.actor, executed.user_id, executed.id))
    with pytest.raises(AdminDsrNotFoundError):
        asyncio.run(rig.execute().execute(rig.actor, uuid4(), uuid4()))

    assert (rig.exports.exports, rig.audit.accesses) == ({}, [])
