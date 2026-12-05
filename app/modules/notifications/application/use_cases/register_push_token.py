from app.common.clock import Clock, utc_now
from app.modules.notifications.domain.entities import PushTokenRegistration, StoredPushToken
from app.modules.notifications.domain.exceptions import PushTokenInvalidError
from app.modules.notifications.domain.interfaces.integrations import (
    PushTokenCipher,
    PushTokenHasher,
)
from app.modules.notifications.domain.interfaces.repositories import (
    PushTokenRepository,
    UnitOfWork,
)
from app.modules.notifications.domain.rules.push_tokens import is_valid_push_token


class RegisterPushTokenUseCase:
    """`notifications_register_push_token` (BRQ-10 S1 step 3, A1, R5, 4.7, AC4, AC5).

    Upserts the token of the caller's session with platform, device language and permission and
    commits. The token is stored AES-GCM encrypted with a SHA-256 lookup hash; a token held by
    another session, of any user, moves to this one. A denied permission is stored too (nothing
    is pushed to it; A1). A malformed token is PUSH_TOKEN_INVALID. The token is never returned
    or logged."""

    def __init__(
        self,
        tokens: PushTokenRepository,
        cipher: PushTokenCipher,
        hasher: PushTokenHasher,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._tokens = tokens
        self._cipher = cipher
        self._hasher = hasher
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, registration: PushTokenRegistration) -> StoredPushToken:
        if not is_valid_push_token(registration.token):
            raise PushTokenInvalidError()
        stored = await self._tokens.save_for_session(
            user_id=registration.user_id,
            session_id=registration.session_id,
            platform=registration.platform,
            language=registration.language,
            permission=registration.permission,
            token_ciphertext=self._cipher.encrypt(registration.token),
            token_hash=self._hasher.hash(registration.token),
            now=self._clock(),
        )
        await self._unit_of_work.commit()
        return stored
