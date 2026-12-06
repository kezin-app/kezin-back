from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.modules.notifications.domain.entities import DeviceLanguage, StoredStaffPushToken
from app.modules.notifications.domain.exceptions import PushTokenInvalidError
from app.modules.notifications.domain.interfaces.integrations import (
    PushTokenCipher,
    PushTokenHasher,
)
from app.modules.notifications.domain.interfaces.repositories import (
    StaffPushTokenRepository,
    UnitOfWork,
)
from app.modules.notifications.domain.rules.push_tokens import is_valid_push_token
from app.modules.notifications.domain.rules.staff_push_tokens import (
    REGISTER_STAFF_PUSH_TOKEN_AUDIT_ACTION,
    STAFF_PUSH_TOKEN_AUDIT_OBJECT_TYPE,
)


class RegisterStaffPushTokenUseCase:
    """`admin_notifications_register_staff_push_token` (notifications.admin.yaml; BRQ-13 A2, AC3,
    R11; Decision D-35).

    Upserts the FCM web-push token of the caller's staff session with the push language and
    commits. The token is stored AES-GCM encrypted with a SHA-256 lookup hash; a token held by
    another session, of this or another staff member, moves to this one. A malformed token is
    PUSH_TOKEN_INVALID. The write is audited (`AuditService.record_action`, last, same
    transaction) without the token: the token is never stored in clear, returned, logged or
    audited."""

    def __init__(
        self,
        tokens: StaffPushTokenRepository,
        cipher: PushTokenCipher,
        hasher: PushTokenHasher,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._tokens = tokens
        self._cipher = cipher
        self._hasher = hasher
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, token: str, language: DeviceLanguage
    ) -> StoredStaffPushToken:
        if not is_valid_push_token(token):
            raise PushTokenInvalidError()
        try:
            stored = await self._tokens.save_for_session(
                user_id=principal.user_id,
                session_id=principal.session_id,
                language=language,
                token_ciphertext=self._cipher.encrypt(token),
                token_hash=self._hasher.hash(token),
                now=self._clock(),
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action=REGISTER_STAFF_PUSH_TOKEN_AUDIT_ACTION,
                module="notifications",
                object_type=STAFF_PUSH_TOKEN_AUDIT_OBJECT_TYPE,
                object_id=stored.id,
                details={"language": stored.language},
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return stored
