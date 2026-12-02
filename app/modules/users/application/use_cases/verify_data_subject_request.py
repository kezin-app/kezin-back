from dataclasses import replace
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.phone_challenge import PhoneChallengeExpired, PhoneChallengeService
from app.common.exceptions.base import ApplicationError
from app.modules.users.application.dto import AdminDataSubjectRequestDto
from app.modules.users.application.mappers.admin_data_subject_request_mapper import (
    admin_data_subject_request,
)
from app.modules.users.domain.enums import DataSubjectRequestStatus
from app.modules.users.domain.exceptions import (
    AdminDsrNotFoundError,
    AdminDsrVerificationExpiredError,
    OtpCodeInvalidError,
)
from app.modules.users.domain.interfaces.repositories import (
    AdminUserRepository,
    DataSubjectRequestRepository,
    UnitOfWork,
)
from app.modules.users.domain.rules.data_subject_requests import (
    ensure_awaiting_verification,
    is_rejected_by_attempts,
    is_verification_expired,
)


class VerifyDataSubjectRequestUseCase:
    """`admin_users_verify_data_subject_request` (users.admin.yaml; BRQ-13 A12, S3 step 3;
    Decision D-11).

    Roles: super_admin, admin. Lock order: the request row. Only a request that waits for its
    code can be verified (`ADMIN_DSR_INVALID_STATE`). A request whose 30 minutes have passed, or
    whose challenge auth no longer knows, becomes `rejected` and answers
    `ADMIN_DSR_VERIFICATION_EXPIRED`. A correct code makes it `verified` (audited). A wrong code
    is `OTP_CODE_INVALID`; the fifth one makes the request `rejected`. A rejection and a counted
    failure are committed first and the error is raised after the commit, so they persist. A
    rejected request is never executed.
    """

    def __init__(
        self,
        requests: DataSubjectRequestRepository,
        users: AdminUserRepository,
        challenges: PhoneChallengeService,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._requests = requests
        self._users = users
        self._challenges = challenges
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, user_id: UUID, request_id: UUID, code: str
    ) -> AdminDataSubjectRequestDto:
        now = self._clock()
        refusal: ApplicationError | None = None
        verified: AdminDataSubjectRequestDto | None = None
        try:
            request = await self._requests.lock_request(user_id, request_id)
            if request is None:
                raise AdminDsrNotFoundError()
            ensure_awaiting_verification(request)
            if request.challenge_id is None or is_verification_expired(request, now):
                await self._requests.mark_rejected(request_id)
                refusal = AdminDsrVerificationExpiredError()
            else:
                try:
                    matched = await self._challenges.verify(
                        self._session, request.challenge_id, code
                    )
                except PhoneChallengeExpired:
                    await self._requests.mark_rejected(request_id)
                    refusal = AdminDsrVerificationExpiredError()
                else:
                    if matched:
                        await self._requests.mark_verified(request_id, now)
                        staff = await self._users.get_staff_refs([request.created_by])
                        verified = admin_data_subject_request(
                            replace(
                                request,
                                status=DataSubjectRequestStatus.VERIFIED,
                                verified_at=now,
                            ),
                            staff,
                        )
                        await audit_write(
                            self._audit,
                            self._session,
                            principal,
                            action="users.data_subject_request.verified",
                            module="users",
                            object_type="user",
                            object_id=user_id,
                            details={"request_id": str(request_id), "kind": request.kind.value},
                        )
                    else:
                        failures = await self._requests.record_failed_attempt(request_id)
                        if is_rejected_by_attempts(failures):
                            await self._requests.mark_rejected(request_id)
                        refusal = OtpCodeInvalidError()
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        if refusal is not None:
            raise refusal
        if verified is None:
            raise AssertionError("a verification ends verified or refused")
        return verified
