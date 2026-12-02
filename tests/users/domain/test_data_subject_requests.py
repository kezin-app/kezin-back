from datetime import timedelta

import pytest

from app.modules.users.domain.enums import DataSubjectRequestStatus as Status
from app.modules.users.domain.exceptions import AdminDsrInvalidStateError, AdminDsrNotVerifiedError
from app.modules.users.domain.rules.data_subject_requests import (
    MAX_FAILED_ATTEMPTS,
    ensure_awaiting_verification,
    ensure_executable,
    is_rejected_by_attempts,
    is_verification_expired,
)
from tests.users.admin_fakes import NOW, make_request


def test_only_a_request_waiting_for_its_code_can_be_verified() -> None:
    ensure_awaiting_verification(make_request(status=Status.AWAITING_VERIFICATION))

    for status in (Status.VERIFIED, Status.EXECUTED, Status.REJECTED):
        with pytest.raises(AdminDsrInvalidStateError):
            ensure_awaiting_verification(make_request(status=status))


def test_only_a_verified_request_is_executed() -> None:
    ensure_executable(make_request(status=Status.VERIFIED))

    with pytest.raises(AdminDsrNotVerifiedError):
        ensure_executable(make_request(status=Status.AWAITING_VERIFICATION))
    for status in (Status.EXECUTED, Status.REJECTED):
        with pytest.raises(AdminDsrInvalidStateError):
            ensure_executable(make_request(status=status))


def test_the_code_window_is_thirty_minutes_and_an_unopened_window_is_expired() -> None:
    request = make_request(expires_in=timedelta(minutes=30))

    assert not is_verification_expired(request, NOW + timedelta(minutes=29, seconds=59))
    assert is_verification_expired(request, NOW + timedelta(minutes=30))
    assert is_verification_expired(make_request(expires_in=None), NOW)


def test_the_fifth_wrong_code_rejects() -> None:
    assert MAX_FAILED_ATTEMPTS == 5
    assert not is_rejected_by_attempts(4)
    assert is_rejected_by_attempts(5)
