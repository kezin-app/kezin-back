"""The creation pipeline (CAP-5; BRQ-10 S1, A2, A3, A4, A7, R4, R6; `notifications.md` §2
"Delivery rules"). The only code that inserts or merges `notifications` rows and requests
`notifications.dispatch`. It runs on the caller's session and never commits, so a rollback of
the caller leaves no row and no job request.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from app.common.clock import Clock
from app.common.contracts.accounts import AccountReader
from app.common.contracts.blocks import BlockReader
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.notifications.application.dto import NotificationDraft
from app.modules.notifications.domain.entities import NewNotification
from app.modules.notifications.domain.enums import DeliveryStatus, NotificationType
from app.modules.notifications.domain.interfaces.repositories import (
    NotificationRepository,
    SettingRepository,
)
from app.modules.notifications.domain.rules.catalog import (
    OPTIONAL_TYPES,
    accepts_recipient_status,
    counts_in_badge,
    is_allowed_variant,
)
from app.modules.notifications.domain.rules.delivery import (
    DISPATCH_JOB_NAME,
    EXCLUDED_SESSION_ARG,
    RETENTION,
    dispatch_queueing_lock,
)
from app.modules.notifications.domain.rules.merge import (
    MERGE_WINDOW,
    merge_event_change_params,
    merge_key,
)
from app.modules.notifications.domain.rules.params import (
    EVENT_TITLE_MAX_LENGTH,
    NotificationParams,
    ParamNotAllowedError,
    build_notification_params,
)
from app.modules.notifications.domain.rules.quiet_hours import held_until

BLOCKABLE_TYPES = frozenset({NotificationType.CHAT_MESSAGE, NotificationType.EVENT_INVITATION})


@dataclass(frozen=True, slots=True)
class _Prepared:
    draft: NotificationDraft
    params: NotificationParams
    event_title: str | None
    merge_key: str | None
    now: datetime
    held_until: datetime | None


async def create_notification(
    draft: NotificationDraft,
    *,
    notifications: NotificationRepository,
    settings: SettingRepository,
    accounts: AccountReader,
    blocks: BlockReader,
    outbox: EventOutbox,
    clock: Clock,
) -> list[UUID]:
    """Creates or merges one row per remaining recipient; returns their ids. Raises
    `ParamNotAllowedError` for a param or variant the type does not allow."""
    prepared = _prepare(draft, clock())
    recipients = await _recipients(draft, settings=settings, accounts=accounts, blocks=blocks)
    notification_ids: list[UUID] = []
    for user_id in recipients:
        notification_id = await _create_one(prepared, user_id, notifications, outbox)
        if notification_id is not None:
            notification_ids.append(notification_id)
    return notification_ids


def _prepare(draft: NotificationDraft, now: datetime) -> _Prepared:
    if not is_allowed_variant(draft.type, draft.variant):
        raise ParamNotAllowedError(f"{draft.type}: variant {draft.variant!r} is not allowed")
    params = build_notification_params(
        draft.type, draft.params, is_private_event=draft.is_private_event
    )
    is_merged = draft.type is NotificationType.EVENT_CHANGED and draft.event_id is not None
    title = draft.event_title.strip()[:EVENT_TITLE_MAX_LENGTH] if draft.event_title else None
    return _Prepared(
        draft=draft,
        params=params,
        event_title=title or None,
        merge_key=merge_key(draft.event_id) if is_merged else None,
        now=now,
        held_until=held_until(draft.type, now),
    )


async def _recipients(
    draft: NotificationDraft,
    *,
    settings: SettingRepository,
    accounts: AccountReader,
    blocks: BlockReader,
) -> Sequence[UUID]:
    candidates = list(dict.fromkeys(draft.recipient_ids))
    if not candidates:
        return ()
    profiles = await accounts.get_notification_profiles(candidates)
    active = [
        user_id
        for user_id in candidates
        if (profile := profiles.get(user_id)) is not None
        and accepts_recipient_status(draft.type, draft.variant, profile.status)
    ]
    if not active:
        return ()
    dropped = set(await accounts.filter_erased(active))
    if draft.type in OPTIONAL_TYPES:
        dropped |= await settings.list_disabled_user_ids(active, draft.type)
    if draft.type in BLOCKABLE_TYPES and draft.author_id is not None:
        pairs = [(user_id, draft.author_id) for user_id in active if user_id not in dropped]
        dropped |= {blocker for blocker, _ in await blocks.has_blocked_batch(pairs)}
    return [user_id for user_id in active if user_id not in dropped]


async def _create_one(
    prepared: _Prepared,
    user_id: UUID,
    notifications: NotificationRepository,
    outbox: EventOutbox,
) -> UUID | None:
    if prepared.merge_key is not None:
        candidate = await notifications.lock_merge_candidate(
            user_id, prepared.merge_key, prepared.now
        )
        if candidate is not None:
            await notifications.apply_merge(
                candidate.id,
                params=merge_event_change_params(candidate.params, prepared.params),
                event_title=prepared.event_title,
                now=prepared.now,
                expires_at=prepared.now + RETENTION,
            )
            await _request_dispatch(outbox, candidate.id, prepared.now, None)
            return candidate.id
    notification = _new_notification(prepared, user_id)
    if not await notifications.insert(notification):
        return None
    if notification.delivery_status is DeliveryStatus.PENDING:
        await _request_dispatch(
            outbox, notification.id, prepared.now, prepared.draft.excluded_session_id
        )
    return notification.id


def _new_notification(prepared: _Prepared, user_id: UUID) -> NewNotification:
    draft = prepared.draft
    return NewNotification(
        id=uuid4(),
        user_id=user_id,
        type=draft.type,
        variant=draft.variant,
        params=prepared.params,
        event_id=draft.event_id,
        event_title=prepared.event_title,
        target=draft.target,
        source_outbox_id=draft.source_outbox_id,
        merge_key=prepared.merge_key,
        merge_window_ends_at=prepared.now + MERGE_WINDOW if prepared.merge_key else None,
        counts_in_badge=counts_in_badge(draft.type),
        delivery_status=DeliveryStatus.HELD if prepared.held_until else DeliveryStatus.PENDING,
        held_until=prepared.held_until,
        created_at=prepared.now,
        expires_at=prepared.now + RETENTION,
    )


async def _request_dispatch(
    outbox: EventOutbox,
    notification_id: UUID,
    version: datetime,
    excluded_session_id: UUID | None,
) -> None:
    args = {"notification_id": str(notification_id)}
    if excluded_session_id is not None:
        args[EXCLUDED_SESSION_ARG] = str(excluded_session_id)
    await outbox.request_job(
        JobRequest(
            job_name=DISPATCH_JOB_NAME,
            args=args,
            queueing_lock=dispatch_queueing_lock(notification_id, version),
        )
    )
