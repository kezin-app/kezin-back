"""Auth implementation of the `StaffCredentialReader` port
(`app/common/contracts/staff_credentials.py`).

Reads `auth_staff_credentials` on the request session (BRQ-13 R11, A2, A17). Consumers: users
(staff account list and detail) and notifications (staff e-mail addresses).
"""

from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.staff_credentials import StaffAccountState, StaffCredentialReader
from app.modules.auth.application.use_cases.get_staff_accounts import GetStaffAccountsUseCase
from app.modules.auth.domain.interfaces.repositories import AuthRepository


class AuthStaffCredentialReader(StaffCredentialReader):
    def __init__(self, repository: AuthRepository, *, clock: Clock = utc_now) -> None:
        self._repository = repository
        self._clock = clock

    async def get_staff_accounts(
        self, user_ids: Sequence[UUID]
    ) -> Mapping[UUID, StaffAccountState]:
        return await GetStaffAccountsUseCase(self._repository, clock=self._clock).execute(user_ids)
