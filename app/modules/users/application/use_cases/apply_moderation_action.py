import logging
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.identity import IdentityReader
from app.common.contracts.sessions import SessionService
from app.common.events.outbox import EventOutbox
from app.modules.users.application.dto import ModerationActionApplied
from app.modules.users.application.operations.apply_account_hold_operation import (
    apply_account_hold,
)
from app.modules.users.application.operations.lock_live_account_operation import lock_live_account
from app.modules.users.domain.entities import NewAccountHold, NewIdentityFlag
from app.modules.users.domain.enums import (
    AccountHoldSource,
    IdentityFlagReason,
    StatusChangeCause,
)
from app.modules.users.domain.interfaces.repositories import (
    AccountHoldRepository,
    IdentityFlagRepository,
)
from app.modules.users.domain.rules.age import IDENTITY_FLAG_DURATION
from app.modules.users.domain.rules.moderation_holds import (
    flags_suspected_minor,
    hold_kind_for_action,
    hold_reason_code,
    is_stale_action,
)

logger = logging.getLogger(__name__)


class ApplyModerationActionUseCase:
    """`reports.moderation_action.applied` → the account hold (users.md §2.1a, §6.2; BRQ-01
    A15, A19; BRQ-13 A6, A7; subscriber `users.apply_moderation_hold`).

    Acts only on an action that targets an account (`target_type` `user`, the account is
    `target_id`): `suspend` adds a `suspension` hold and `ban` a `ban` hold (source
    `reports_action`, `source_ref` = `action_id`, `reason_code` = the lowercased rule code,
    `case_id`, `starts_at`, `ends_at`); any other action type changes nothing. A suspected-minor
    suspension also writes one `suspected_minor` flag (30 days from `occurred_at`) per identity
    hash of the account, unless an active one already exists for it. An unknown or erased
    account is dropped, and so is a stale action (`ends_at` not after now, or before `starts_at`,
    logged `moderation_action_stale`). The hold's unique key makes a re-emitted action a no-op. The status is
    written only by `apply_account_hold`. Runs on the delivery's session and never commits.
    """

    def __init__(
        self,
        holds: AccountHoldRepository,
        accounts: AccountReader,
        identities: IdentityReader,
        flags: IdentityFlagRepository,
        outbox: EventOutbox,
        sessions: SessionService,
        access_state: AccessStateStore,
        session: AsyncSession,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._holds = holds
        self._accounts = accounts
        self._identities = identities
        self._flags = flags
        self._outbox = outbox
        self._sessions = sessions
        self._access_state = access_state
        self._session = session
        self._clock = clock

    async def execute(self, action: ModerationActionApplied) -> bool:
        """Returns whether the action was one users acts on (a hold was offered to the account)."""
        kind = hold_kind_for_action(action.action_type, action.target_type)
        if kind is None:
            return False
        user_id = action.target_id
        now = self._clock()
        if is_stale_action(action.starts_at, action.ends_at, now):
            logger.info(
                "moderation_action_stale action_id=%s user_id=%s", action.action_id, user_id
            )
            return False
        if await lock_live_account(self._holds, self._accounts, user_id) is None:
            logger.info("users_moderation_dropped user_id=%s reason=unknown_or_erased", user_id)
            return False
        await apply_account_hold(
            self._holds,
            self._outbox,
            self._sessions,
            self._access_state,
            self._session,
            user_id=user_id,
            add=NewAccountHold(
                kind=kind,
                source=AccountHoldSource.REPORTS_ACTION,
                source_ref=action.action_id,
                starts_at=action.starts_at,
                ends_at=action.ends_at,
                reason_code=hold_reason_code(action.rule_code),
                case_id=action.case_id,
            ),
            cause=StatusChangeCause.MODERATION_APPLIED,
            now=now,
        )
        if flags_suspected_minor(kind, action.is_suspected_minor):
            await self._flag_identities(user_id, action, now)
        return True

    async def _flag_identities(
        self, user_id: UUID, action: ModerationActionApplied, now: datetime
    ) -> None:
        flagged_until = action.occurred_at + IDENTITY_FLAG_DURATION
        for identity_hash in await self._identities.get_identity_hashes(user_id):
            existing = await self._flags.get_active_flag(identity_hash, now)
            if (
                existing is not None
                and existing.reason is IdentityFlagReason.SUSPECTED_MINOR
                and existing.user_id == user_id
            ):
                continue
            await self._flags.insert_flag(
                NewIdentityFlag(
                    identity_hash=identity_hash,
                    reason=IdentityFlagReason.SUSPECTED_MINOR,
                    flagged_until=flagged_until,
                    first_date_of_birth=None,
                    user_id=user_id,
                ),
                now,
            )
