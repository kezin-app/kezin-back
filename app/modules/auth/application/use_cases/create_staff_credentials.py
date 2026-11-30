from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.staff_credentials import StaffEmailTaken, StaffSetupInvite
from app.modules.auth.domain.interfaces.integrations import SetupTokenGenerator
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.rules.staff_credentials import SETUP_TOKEN_TTL, normalize_staff_email


class CreateStaffCredentialsUseCase:
    """`StaffCredentialService.create_credentials` (`app/common/contracts/staff_credentials.py`):
    works in the caller's transaction and never commits.

    Inserts the credentials row with the lower-cased e-mail and a setup link valid for 72 hours;
    only the SHA-256 of the token is stored and the clear token is returned once. No password is
    set. Raises `StaffEmailTaken` when the e-mail is used by another account or the account has
    credentials already; nothing is written then. Lock order: the users row (caller), then the
    new credentials row. The clock is read once.
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        setup_tokens: SetupTokenGenerator,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._setup_tokens = setup_tokens
        self._clock = clock

    async def execute(self, user_id: UUID, email: str, is_emergency: bool) -> StaffSetupInvite:
        expires_at = self._clock() + SETUP_TOKEN_TTL
        token = self._setup_tokens.generate()
        added = await self._auth.add_staff_credentials(
            user_id=user_id,
            email=normalize_staff_email(email),
            setup_token_hash=self._setup_tokens.hash(token),
            setup_token_expires_at=expires_at,
            is_emergency=is_emergency,
        )
        if not added:
            raise StaffEmailTaken()
        return StaffSetupInvite(setup_token=token, expires_at=expires_at)
