from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.modules.auth.application.dto import StaffIdentityDto, StaffMeDto
from app.modules.auth.application.operations.get_staff_display_name_operation import (
    get_staff_display_name,
)
from app.modules.auth.domain.exceptions import InvalidTokenError, SessionIdleExpiredError
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.interfaces.stores import StaffActivityStore
from app.modules.auth.domain.rules.staff_sign_in import idle_expires_at, is_idle


class GetCurrentStaffUseCase:
    """`admin_auth_get_current_staff` (auth.yaml; BRQ-13 A16, R11): identity of the signed-in
    staff member and `idle_expires_at` = last activity + 30 minutes (informational, no warning).

    A read: no transaction, no lock. The request just recorded its own activity, so the key is
    there; if it vanished meanwhile the session is idle (SESSION_IDLE_EXPIRED), and credentials
    or a person that are gone are INVALID_TOKEN (the token no longer matches an account). The
    clock is read once. The
    role is the account's current role (the token's role equals it, `ver` was checked).
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        account_reader: AccountReader,
        person_reader: PersonReader,
        activity_store: StaffActivityStore,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._accounts = account_reader
        self._people = person_reader
        self._activity = activity_store
        self._clock = clock

    async def execute(self, user_id: UUID, session_id: UUID) -> StaffMeDto:
        now = self._clock()
        last_activity = await self._activity.get(session_id)
        if last_activity is None or is_idle(last_activity, now):
            raise SessionIdleExpiredError()
        summary = await self._accounts.get_account_summary(user_id)
        credentials = next(iter(await self._auth.list_staff_credentials([user_id])), None)
        if summary is None or credentials is None:
            raise InvalidTokenError()
        display_name = await get_staff_display_name(self._people, credentials)
        if display_name is None:
            raise InvalidTokenError()
        return StaffMeDto(
            staff=StaffIdentityDto(
                user_id=user_id,
                email=credentials.email,
                display_name=display_name,
                role=summary.role,
                is_emergency=credentials.is_emergency,
            ),
            idle_expires_at=idle_expires_at(last_activity),
        )
