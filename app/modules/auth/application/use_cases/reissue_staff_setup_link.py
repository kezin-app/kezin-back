from uuid import UUID

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.staff_credentials import StaffCredentialsNotFound, StaffSetupInvite
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.operations.revoke_all_user_sessions_operation import (
    revoke_all_user_sessions,
)
from app.modules.auth.domain.interfaces.integrations import SetupTokenGenerator
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.rules.staff_credentials import SETUP_TOKEN_TTL


class ReissueStaffSetupLinkUseCase:
    """`StaffCredentialService.reissue_setup_link` (Decision D-33): works in the caller's
    transaction and never commits.

    Replaces the setup link (the earlier link is void), clears the password, the failed-attempt
    counter and the lock, and revokes the member's sessions with reason `account_status`
    (`auth.session.revoked` per session). A disabled account stays disabled. Raises
    `StaffCredentialsNotFound` without credentials. Lock order: the users row (caller), the
    credentials row, then the user's sessions in ascending id. The clock is read once.
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        outbox: EventOutbox,
        access_state: AccessStateStore,
        setup_tokens: SetupTokenGenerator,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._outbox = outbox
        self._access_state = access_state
        self._setup_tokens = setup_tokens
        self._clock = clock

    async def execute(self, user_id: UUID) -> StaffSetupInvite:
        now = self._clock()
        if await self._auth.lock_staff_credentials(user_id) is None:
            raise StaffCredentialsNotFound()
        token = self._setup_tokens.generate()
        expires_at = now + SETUP_TOKEN_TTL
        await self._auth.replace_setup_link(
            user_id,
            setup_token_hash=self._setup_tokens.hash(token),
            setup_token_expires_at=expires_at,
        )
        await revoke_all_user_sessions(
            self._auth,
            self._outbox,
            self._access_state,
            user_id=user_id,
            reason="account_status",
            at=now,
        )
        return StaffSetupInvite(setup_token=token, expires_at=expires_at)
