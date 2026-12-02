from dataclasses import replace
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.phone_challenge import (
    PhoneChallengeDeliveryFailed,
    PhoneChallengeNoPhone,
    PhoneChallengeService,
)
from app.modules.users.application.dto import AdminDataSubjectRequestDto
from app.modules.users.application.mappers.admin_data_subject_request_mapper import (
    admin_data_subject_request,
)
from app.modules.users.domain.entities import NewDataSubjectRequest
from app.modules.users.domain.enums import DataSubjectRequestKind, ReceivedVia, UserRole
from app.modules.users.domain.exceptions import (
    AdminDsrAlreadyOpenError,
    AdminDsrPhoneMissingError,
    OtpDeliveryFailedError,
    UserNotFoundError,
)
from app.modules.users.domain.interfaces.repositories import (
    AccountHoldRepository,
    AdminUserRepository,
    DataSubjectRequestRepository,
    UnitOfWork,
)


class CreateDataSubjectRequestUseCase:
    """`admin_users_create_data_subject_request` (users.admin.yaml; BRQ-13 S3 step 3, A12, R7;
    Decision Q-ADMIN-USERS-2).

    Roles: super_admin, admin. Lock order: the users row, then the new request row (the
    challenge itself is in Redis, DEC-C3). Only an app account has a request (`USER_NOT_FOUND`
    otherwise). A second open request of the same kind is `ADMIN_DSR_ALREADY_OPEN` (the partial
    unique index). `PhoneChallengeService.send_code` sends the 6-digit SMS code to the registered
    phone; an account without one is `ADMIN_DSR_PHONE_MISSING`, a failing provider
    `OTP_DELIVERY_FAILED`, and nothing is stored in either case. The request keeps the challenge
    id and the 30-minute window the challenge reports. Audited, last; the code and the phone are
    never logged.
    """

    def __init__(
        self,
        accounts: AccountHoldRepository,
        requests: DataSubjectRequestRepository,
        users: AdminUserRepository,
        challenges: PhoneChallengeService,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._accounts = accounts
        self._requests = requests
        self._users = users
        self._challenges = challenges
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self,
        principal: StaffPrincipal,
        user_id: UUID,
        *,
        kind: DataSubjectRequestKind,
        received_via: ReceivedVia,
        received_at: datetime,
        note: str | None,
    ) -> AdminDataSubjectRequestDto:
        now = self._clock()
        try:
            account = (await self._accounts.lock_accounts([user_id])).get(user_id)
            if account is None or account.role is not UserRole.USER:
                raise UserNotFoundError()
            request = await self._requests.insert_request(
                user_id,
                NewDataSubjectRequest(
                    kind=kind,
                    received_via=received_via,
                    received_at=received_at,
                    note=note,
                    created_by=principal.user_id,
                    created_at=now,
                ),
            )
            if request is None:
                raise AdminDsrAlreadyOpenError()
            try:
                challenge = await self._challenges.send_code(self._session, user_id)
            except PhoneChallengeNoPhone:
                raise AdminDsrPhoneMissingError() from None
            except PhoneChallengeDeliveryFailed:
                raise OtpDeliveryFailedError() from None
            await self._requests.set_challenge(
                request.id,
                challenge_id=challenge.challenge_id,
                sent_at=now,
                expires_at=challenge.expires_at,
            )
            staff = await self._users.get_staff_refs([principal.user_id])
            created = admin_data_subject_request(
                replace(
                    request,
                    challenge_id=challenge.challenge_id,
                    verification_sent_at=now,
                    verification_expires_at=challenge.expires_at,
                ),
                staff,
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="users.data_subject_request.created",
                module="users",
                object_type="user",
                object_id=user_id,
                details={
                    "request_id": str(request.id),
                    "kind": kind.value,
                    "received_via": received_via.value,
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return created
