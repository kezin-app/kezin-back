"""Data-subject requests staff run (BRQ-13 S3 step 3, A12, R7, R8, AC9; users.md §2.9; Decision
D-11).

The person confirms the request with a code sent to the registered phone. The code is valid for
30 minutes and five wrong codes reject the request; a rejected request is never executed.
"""

from datetime import datetime
from typing import Final

from app.modules.users.domain.entities import DataSubjectRequest
from app.modules.users.domain.enums import DataSubjectRequestStatus
from app.modules.users.domain.exceptions import (
    AdminDsrInvalidStateError,
    AdminDsrNotVerifiedError,
)

MAX_FAILED_ATTEMPTS: Final = 5


def ensure_awaiting_verification(request: DataSubjectRequest) -> None:
    """Only a request that waits for its code can be verified (`ADMIN_DSR_INVALID_STATE`)."""
    if request.status is not DataSubjectRequestStatus.AWAITING_VERIFICATION:
        raise AdminDsrInvalidStateError()


def ensure_executable(request: DataSubjectRequest) -> None:
    """Only a verified request is executed: one that waits for its code is
    `ADMIN_DSR_NOT_VERIFIED`, a rejected or executed one `ADMIN_DSR_INVALID_STATE`."""
    if request.status is DataSubjectRequestStatus.AWAITING_VERIFICATION:
        raise AdminDsrNotVerifiedError()
    if request.status is not DataSubjectRequestStatus.VERIFIED:
        raise AdminDsrInvalidStateError()


def is_verification_expired(request: DataSubjectRequest, now: datetime) -> bool:
    """True once the 30-minute window of the code has ended (or never opened)."""
    return request.verification_expires_at is None or now >= request.verification_expires_at


def is_rejected_by_attempts(failed_attempts: int) -> bool:
    return failed_attempts >= MAX_FAILED_ATTEMPTS
