import asyncio
import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.account_merge import AccountMergeNotAllowed, AccountMergeService
from app.common.contracts.accounts import AccountReader, AccountSummary
from app.common.contracts.consents import ConsentStatusReader
from app.common.contracts.sessions import SessionDevice, SessionService
from app.common.events.outbox import EventOutbox
from app.common.exceptions.base import ApplicationError
from app.modules.auth.application.dto import SignedInDto
from app.modules.auth.application.operations.sign_in_account_operation import sign_in_account
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.events import identity_linked_event
from app.modules.auth.domain.exceptions import (
    AccountDeletionPendingError,
    AccountLinkNotAllowedError,
    LinkTokenInvalidError,
)
from app.modules.auth.domain.interfaces.integrations import LinkTokenGenerator
from app.modules.auth.domain.interfaces.repositories import AuthRepository, UnitOfWork
from app.modules.auth.domain.interfaces.stores import AccountLinkStore
from app.modules.auth.domain.rules.account_link import PendingAccountLink

logger = logging.getLogger(__name__)

_PHONE = AuthIdentityProvider.PHONE.value


class ConfirmAccountLinkUseCase:
    """`auth_confirm_account_link` (auth.yaml; BRQ-01 A12, R5, AC8; Decision Q-AUTH-1).

    The link token is consumed first with one GETDEL (single use; spent even when the link then
    fails). An unknown, used or expired token, or one issued to another user, is
    LINK_TOKEN_INVALID (the foreign one also logs a WARNING).

    Then, in one transaction and in the `_ports.md` lock order (an advisory lock on the
    caller's identity changes, shared with the phone verification, the `auth_identities` rows of
    both accounts, then the users rows inside `AccountMergeService`, then the provisional
    account's `auth_sessions` rows inside `SessionService`):

    - account A must still exist (ACCOUNT_LINK_NOT_ALLOWED) and must not wait for deletion
      (ACCOUNT_DELETION_PENDING), checked again once the merge holds the users rows, and that
      second read gives the new session's scope and restriction;
    - A must still own the phone, the caller must still have no phone and must have an Apple or
      Google identity, and A must have no identity of the same provider
      (ACCOUNT_LINK_NOT_ALLOWED);
    - the caller's Apple / Google identity moves to A, the provisional account is closed through
      `AccountMergeService` (`AccountMergeNotAllowed` is ACCOUNT_LINK_NOT_ALLOWED), a session for
      A is issued on this device (restricted for a suspended or banned A),
      `auth.identity.linked` is emitted, and last the provisional account's sessions are revoked
      (`account_linked`).

    Any failure rolls the whole transaction back, so identities, accounts and sessions stay as
    they were; an unexpected one logs an ERROR. The revocation writes its cache tombstones before
    the commit (fail closed), so only a failure after that last step (a failed commit or a
    cancelled request) leaves the caller's sessions answering SESSION_REVOKED until the cache
    TTL ends.
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        account_reader: AccountReader,
        account_merge: AccountMergeService,
        consent_reader: ConsentStatusReader,
        session_service: SessionService,
        session: AsyncSession,
        outbox: EventOutbox,
        link_store: AccountLinkStore,
        link_tokens: LinkTokenGenerator,
        unit_of_work: UnitOfWork,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._accounts = account_reader
        self._merge = account_merge
        self._sessions = session_service
        self._session = session
        self._consents = consent_reader
        self._outbox = outbox
        self._links = link_store
        self._link_tokens = link_tokens
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, link_token: str, device: SessionDevice) -> SignedInDto:
        link = await self._links.take(self._link_tokens.hash(link_token))
        if link is None or self._clock() >= link.expires_at:
            raise LinkTokenInvalidError()
        if link.from_user_id != user_id:
            logger.warning(
                "account_link_token_foreign user_id=%s issued_to=%s", user_id, link.from_user_id
            )
            raise LinkTokenInvalidError()
        try:
            result = await self._link(link, device)
            await self._unit_of_work.commit()
        except BaseException as exc:
            if not isinstance(exc, (ApplicationError, asyncio.CancelledError)):
                logger.error(
                    "account_link_failed from_user_id=%s to_user_id=%s error=%s",
                    link.from_user_id,
                    link.to_user_id,
                    type(exc).__name__,
                )
            await self._rollback_quietly(link)
            raise
        logger.info(
            "account_linked from_user_id=%s to_user_id=%s scope=%s",
            link.from_user_id,
            link.to_user_id,
            result.session_scope.value,
        )
        return result

    async def _link(self, link: PendingAccountLink, device: SessionDevice) -> SignedInDto:
        # Serializes with a concurrent phone verification of the caller (it could otherwise
        # bind a phone to the account this link closes).
        await self._auth.lock_identity_changes(link.from_user_id)
        identities = await self._auth.lock_identities([link.from_user_id, link.to_user_id])
        await self._target_account(link)
        caller = [identity for identity in identities if identity.user_id == link.from_user_id]
        target = [identity for identity in identities if identity.user_id == link.to_user_id]
        if not any(i.provider == _PHONE and i.subject == link.phone for i in target):
            raise AccountLinkNotAllowedError(reason="phone_owner_changed")
        if any(identity.provider == _PHONE for identity in caller):
            raise AccountLinkNotAllowedError(reason="provisional_account_has_phone")
        moved = sorted(AuthIdentityProvider(identity.provider) for identity in caller)
        if not moved:
            raise AccountLinkNotAllowedError(reason="no_provider_identity")
        if {provider.value for provider in moved} & {identity.provider for identity in target}:
            raise AccountLinkNotAllowedError(reason="provider_already_linked")

        await self._auth.move_identities(
            from_user_id=link.from_user_id, to_user_id=link.to_user_id, providers=moved
        )
        try:
            await self._merge.close_provisional_account(
                self._session, link.from_user_id, link.to_user_id
            )
        except AccountMergeNotAllowed as exc:
            raise AccountLinkNotAllowedError(reason="merge_not_allowed") from exc
        # Read again now that the merge holds both users rows: scope and restriction must be
        # those of A at the commit, not before the locks.
        summary = await self._target_account(link)
        signed_in = await sign_in_account(
            self._consents, self._sessions, self._session, summary=summary, device=device
        )
        linked_at = self._clock()
        for provider in moved:
            await self._outbox.emit(
                identity_linked_event(
                    user_id=link.to_user_id,
                    provider=provider.value,
                    from_user_id=link.from_user_id,
                    linked_at=linked_at,
                )
            )
        await self._sessions.revoke_all_sessions(self._session, link.from_user_id, "account_linked")
        return signed_in

    async def _target_account(self, link: PendingAccountLink) -> AccountSummary:
        """Account A, refused when it no longer exists or waits for deletion."""
        summary = await self._accounts.get_account_summary(link.to_user_id)
        if summary is None or summary.status == "deleted":
            raise AccountLinkNotAllowedError(reason="account_not_available")
        if summary.status == "deletion_requested":
            raise AccountDeletionPendingError(deletion_due_on=summary.deletion_due_on)
        return summary

    async def _rollback_quietly(self, link: PendingAccountLink) -> None:
        """Roll back without letting a rollback failure hide the original error."""
        try:
            await self._unit_of_work.rollback()
        except BaseException:
            logger.error(
                "account_link_rollback_failed from_user_id=%s", link.from_user_id, exc_info=True
            )
