"""Event subscribers chats declares (`chats.md` §6.2). The composition root builds them and lists
them in `build_subscribers()`. Delivery is deduplicated by the platform inbox; the chat is keyed
by the payload `event_id` (the meetup id), never by the envelope `outbox_id`."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.after_commit import register_after_commit
from app.common.contracts import (
    blocks_events,
    events_events,
    participations_events,
    users_events,
)
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.reports_events import (
    MODERATION_ACTION_APPLIED,
    MODERATION_ACTION_APPLIED_VERSION,
    MODERATION_ACTION_REVERTED,
    MODERATION_ACTION_REVERTED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.chats.application.dto import (
    ChatStateRealtime,
    MessageModerationCommand,
    PublishedEvent,
)
from app.modules.chats.application.mappers.moderation_event_mapper import (
    parse_applied,
    parse_reverted,
)
from app.modules.chats.application.use_cases.apply_message_moderation import (
    ApplyMessageModerationUseCase,
)
from app.modules.chats.application.use_cases.cancel_chat import CancelChatUseCase
from app.modules.chats.application.use_cases.close_user_sockets import CloseUserSocketsUseCase
from app.modules.chats.application.use_cases.create_or_resume_chat import (
    CreateOrResumeChatUseCase,
)
from app.modules.chats.application.use_cases.delete_chat import DeleteChatUseCase
from app.modules.chats.application.use_cases.erase_user_chat_data import (
    EraseUserChatDataUseCase,
)
from app.modules.chats.application.use_cases.freeze_chat import FreezeChatUseCase
from app.modules.chats.application.use_cases.publish_blocker_unread import (
    PublishBlockerUnreadUseCase,
)
from app.modules.chats.application.use_cases.publish_member_unread import (
    PublishMemberUnreadUseCase,
)
from app.modules.chats.application.use_cases.revoke_chat_membership import (
    RevokeChatMembershipUseCase,
)
from app.modules.chats.application.use_cases.update_chat_end import UpdateChatEndUseCase
from app.modules.chats.domain.interfaces.repositories import (
    ChatRepository,
    MessageModerationRepository,
)
from app.modules.chats.domain.interfaces.stores import ChatRealtimeStore, ChatSocketRegistryStore
from app.modules.chats.domain.rules.socket_session import CLOSE_FORBIDDEN, closes_on_status_change

logger = logging.getLogger(__name__)

CREATE_ON_PUBLISHED_SUBSCRIBER: Final = "chats.create_on_event_published"
UPDATE_END_ON_CHANGED_SUBSCRIBER: Final = "chats.update_end_on_event_changed"
FREEZE_ON_HIDDEN_SUBSCRIBER: Final = "chats.freeze_on_event_hidden"
FREEZE_ON_UNPUBLISHED_SUBSCRIBER: Final = "chats.freeze_on_event_unpublished"
CANCEL_ON_CANCELLED_SUBSCRIBER: Final = "chats.cancel_on_event_cancelled"
DELETE_ON_DATA_PURGED_SUBSCRIBER: Final = "chats.delete_on_event_data_purged"
APPLY_MESSAGE_MODERATION_SUBSCRIBER: Final = "chats.apply_message_moderation"
REVERT_MESSAGE_MODERATION_SUBSCRIBER: Final = "chats.revert_message_moderation"
ERASE_ON_USER_DELETED_SUBSCRIBER: Final = "chats.erase_on_user_deleted"
RELEASE_ON_HOLD_RELEASED_SUBSCRIBER: Final = "chats.release_on_legal_hold_released"
CLOSE_SOCKETS_ON_USER_DELETED_SUBSCRIBER: Final = "chats.close_sockets_on_user_deleted"
CLOSE_SOCKETS_ON_STATUS_CHANGED_SUBSCRIBER: Final = "chats.close_sockets_on_status_changed"
REVOKE_ON_PARTICIPATION_ENDED_SUBSCRIBER: Final = "chats.revoke_membership_on_participation_ended"
UNREAD_ON_PARTICIPATION_JOINED_SUBSCRIBER: Final = "chats.publish_unread_on_participation_joined"
UNREAD_ON_BLOCK_CREATED_SUBSCRIBER: Final = "chats.publish_unread_on_block_created"
UNREAD_ON_BLOCK_REMOVED_SUBSCRIBER: Final = "chats.publish_unread_on_block_removed"

ChatsFor = Callable[[AsyncSession], ChatRepository]
EventsFor = Callable[[AsyncSession], EventReader]
OutboxFor = Callable[[AsyncSession], EventOutbox]
MessagesFor = Callable[[AsyncSession], MessageModerationRepository]
MembershipsFor = Callable[[AsyncSession], EventMembershipReader]
BlocksFor = Callable[[AsyncSession], BlockReader]
RealtimeFor = Callable[[], ChatRealtimeStore]
RegistryFor = Callable[[], ChatSocketRegistryStore]
StateFramesFor = Callable[[AsyncSession], ChatStateRealtime | None]


def state_frames_for(
    chats_for: ChatsFor,
    memberships_for: MembershipsFor,
    blocks_for: BlocksFor,
    realtime_for: RealtimeFor,
) -> StateFramesFor:
    """What the lifecycle reactions push `chat_state_changed` with: the members and their counts
    over the delivery's session, the frames after the worker's commit (Decision D-CHT-61)."""

    def build(session: AsyncSession) -> ChatStateRealtime:
        return ChatStateRealtime(
            chats=chats_for(session),
            memberships=memberships_for(session),
            blocks=blocks_for(session),
            realtime=realtime_for(),
            after_commit=lambda callback: register_after_commit(session, callback),
        )

    return build


def _no_state_frames(_session: AsyncSession) -> None:
    return None


def _uuid(value: object) -> UUID:
    return UUID(str(value))


def _time(value: object) -> datetime:
    return datetime.fromisoformat(str(value))


class _CreateOnPublishedSubscriber(Subscriber):
    name = CREATE_ON_PUBLISHED_SUBSCRIBER
    event_name = events_events.EVENT_PUBLISHED
    event_version = events_events.EVENT_PUBLISHED_VERSION

    def __init__(
        self,
        chats_for: ChatsFor,
        events_for: EventsFor,
        outbox_for: OutboxFor,
        frames_for: StateFramesFor,
    ) -> None:
        self._chats_for = chats_for
        self._events_for = events_for
        self._outbox_for = outbox_for
        self._frames_for = frames_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        await CreateOrResumeChatUseCase(
            self._chats_for(session),
            self._events_for(session),
            self._outbox_for(session),
            state_frames=self._frames_for(session),
        ).execute(
            PublishedEvent(
                event_id=_uuid(p["event_id"]),
                organizer_id=_uuid(p["organizer_id"]),
                end_at=_time(p["end_at"]),
                published_at=_time(p["published_at"]),
                is_resume=bool(p.get("is_resume", False)),
            )
        )


class _UpdateEndOnChangedSubscriber(Subscriber):
    """Only an edit that changed `end_at` moves the read-only time."""

    name = UPDATE_END_ON_CHANGED_SUBSCRIBER
    event_name = events_events.EVENT_CHANGED
    event_version = events_events.EVENT_CHANGED_VERSION

    def __init__(self, chats_for: ChatsFor, frames_for: StateFramesFor) -> None:
        self._chats_for = chats_for
        self._frames_for = frames_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        new = p.get("new")
        if "end_at" not in p.get("changed_fields", []) or not isinstance(new, dict):
            return
        if new.get("end_at") is None:
            return
        await UpdateChatEndUseCase(
            self._chats_for(session), state_frames=self._frames_for(session)
        ).execute(_uuid(p["event_id"]), _time(new["end_at"]))


class _FreezeOnHiddenSubscriber(Subscriber):
    name = FREEZE_ON_HIDDEN_SUBSCRIBER
    event_name = events_events.EVENT_HIDDEN
    event_version = events_events.EVENT_HIDDEN_VERSION

    def __init__(
        self, chats_for: ChatsFor, events_for: EventsFor, frames_for: StateFramesFor
    ) -> None:
        self._chats_for = chats_for
        self._events_for = events_for
        self._frames_for = frames_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        await FreezeChatUseCase(
            self._chats_for(session),
            self._events_for(session),
            state_frames=self._frames_for(session),
        ).execute(_uuid(p["event_id"]), _time(p["hidden_at"]))


class _FreezeOnUnpublishedSubscriber(Subscriber):
    """Only an unpublish from `published` freezes; an event in review has no chat (AD-16 T5b)."""

    name = FREEZE_ON_UNPUBLISHED_SUBSCRIBER
    event_name = events_events.EVENT_UNPUBLISHED
    event_version = events_events.EVENT_UNPUBLISHED_VERSION

    def __init__(
        self, chats_for: ChatsFor, events_for: EventsFor, frames_for: StateFramesFor
    ) -> None:
        self._chats_for = chats_for
        self._events_for = events_for
        self._frames_for = frames_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if p.get("previous_state") != "published":
            return
        await FreezeChatUseCase(
            self._chats_for(session),
            self._events_for(session),
            state_frames=self._frames_for(session),
        ).execute(_uuid(p["event_id"]), _time(p["unpublished_at"]))


class _CancelOnCancelledSubscriber(Subscriber):
    name = CANCEL_ON_CANCELLED_SUBSCRIBER
    event_name = events_events.EVENT_CANCELLED
    event_version = events_events.EVENT_CANCELLED_VERSION

    def __init__(self, chats_for: ChatsFor, frames_for: StateFramesFor) -> None:
        self._chats_for = chats_for
        self._frames_for = frames_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        await CancelChatUseCase(
            self._chats_for(session), state_frames=self._frames_for(session)
        ).execute(_uuid(p["event_id"]), _time(p["cancelled_at"]))


class _DeleteOnDataPurgedSubscriber(Subscriber):
    name = DELETE_ON_DATA_PURGED_SUBSCRIBER
    event_name = events_events.EVENT_DATA_PURGED
    event_version = events_events.EVENT_DATA_PURGED_VERSION

    def __init__(self, chats_for: ChatsFor) -> None:
        self._chats_for = chats_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        await DeleteChatUseCase(self._chats_for(session)).execute(
            _uuid(p["event_id"]), _time(p["purged_at"])
        )


@dataclass(frozen=True)
class ModerationDeps:
    """What the message moderation subscribers build their use case from."""

    chats_for: ChatsFor
    messages_for: MessagesFor
    memberships_for: MembershipsFor
    blocks_for: BlocksFor
    outbox_for: OutboxFor
    realtime_for: RealtimeFor


class _MessageModerationSubscriber(Subscriber):
    def __init__(self, deps: ModerationDeps) -> None:
        self._deps = deps

    async def _apply(self, command: MessageModerationCommand, session: AsyncSession) -> bool:
        deps = self._deps
        return await ApplyMessageModerationUseCase(
            deps.chats_for(session),
            deps.messages_for(session),
            deps.memberships_for(session),
            deps.blocks_for(session),
            deps.realtime_for(),
            deps.outbox_for(session),
            lambda callback: register_after_commit(session, callback),
        ).execute(command)


class _ApplyMessageModerationSubscriber(_MessageModerationSubscriber):
    """`reports.moderation_action.applied`: `hide_content` or `remove_content` on a message."""

    name = APPLY_MESSAGE_MODERATION_SUBSCRIBER
    event_name = MODERATION_ACTION_APPLIED
    event_version = MODERATION_ACTION_APPLIED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        command = parse_applied(event.payload)
        if command is None:
            return
        applied = await self._apply(command, session)
        logger.info(
            "chat_moderation_applied action_id=%s message_id=%s changed=%s",
            command.action_id,
            command.message_id,
            applied,
        )


class _RevertMessageModerationSubscriber(_MessageModerationSubscriber):
    """`reports.moderation_action.reverted`: the restore of a hidden or removed message."""

    name = REVERT_MESSAGE_MODERATION_SUBSCRIBER
    event_name = MODERATION_ACTION_REVERTED
    event_version = MODERATION_ACTION_REVERTED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        command = parse_reverted(event.payload)
        if command is None:
            return
        restored = await self._apply(command, session)
        logger.info(
            "chat_moderation_reverted action_id=%s message_id=%s changed=%s",
            command.action_id,
            command.message_id,
            restored,
        )


def message_moderation_subscribers(deps: ModerationDeps) -> tuple[Subscriber, ...]:
    """Hide, remove and restore of messages (CAP-10; BRQ-09 S2 step 3, A11, AC10; BRQ-13 A10)."""
    return (
        _ApplyMessageModerationSubscriber(deps),
        _RevertMessageModerationSubscriber(deps),
    )


def chat_lifecycle_subscribers(
    chats_for: ChatsFor,
    events_for: EventsFor,
    outbox_for: OutboxFor,
    frames_for: StateFramesFor = _no_state_frames,
) -> tuple[Subscriber, ...]:
    """The six reactions to the event lifecycle (CAP-2; AD-16 T1, T4-T8, T10). With `frames_for`
    (built by `state_frames_for`) a change of the served state or `read_only_at` is pushed as
    `chat_state_changed` after the commit (Decision D-CHT-61)."""
    return (
        _CreateOnPublishedSubscriber(chats_for, events_for, outbox_for, frames_for),
        _UpdateEndOnChangedSubscriber(chats_for, frames_for),
        _FreezeOnHiddenSubscriber(chats_for, events_for, frames_for),
        _FreezeOnUnpublishedSubscriber(chats_for, events_for, frames_for),
        _CancelOnCancelledSubscriber(chats_for, frames_for),
        _DeleteOnDataPurgedSubscriber(chats_for),
    )


class _EraseOnUserDeletedSubscriber(Subscriber):
    """`users.user.deleted` v2: the user's read markers go; messages stay (D-CHT-1)."""

    name = ERASE_ON_USER_DELETED_SUBSCRIBER
    event_name = users_events.USER_DELETED
    event_version = users_events.USER_DELETED_VERSION

    def __init__(self, chats_for: ChatsFor) -> None:
        self._chats_for = chats_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        await EraseUserChatDataUseCase(self._chats_for(session)).erase(
            _uuid(p["user_id"]), p.get("held_scopes", [])
        )


class _ReleaseOnHoldReleasedSubscriber(Subscriber):
    """`users.legal_hold.released` v1 for module chats: no stored change (D-CHT-1)."""

    name = RELEASE_ON_HOLD_RELEASED_SUBSCRIBER
    event_name = users_events.LEGAL_HOLD_RELEASED
    event_version = users_events.LEGAL_HOLD_RELEASED_VERSION

    def __init__(self, chats_for: ChatsFor) -> None:
        self._chats_for = chats_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        await EraseUserChatDataUseCase(self._chats_for(session)).release(
            _uuid(p["user_id"]),
            str(p.get("module", "")),
            [_uuid(object_id) for object_id in p.get("object_ids", [])],
        )


def erasure_subscribers(chats_for: ChatsFor) -> tuple[Subscriber, ...]:
    """Erasure and held scopes (CAP-11; BRQ-09 A11; BRQ-02 S5.3, A8; AD-4)."""
    return (
        _EraseOnUserDeletedSubscriber(chats_for),
        _ReleaseOnHoldReleasedSubscriber(chats_for),
    )


class _CloseSocketsOnUserDeletedSubscriber(Subscriber):
    """`users.user.deleted` v2: the user's sockets close with 4403 (chats.md §6.2; CAP-9). The
    read markers go in `chats.erase_on_user_deleted`; this reaction only closes sockets, so a
    Redis outage never holds the erasure back (Decision D-CHT-60)."""

    name = CLOSE_SOCKETS_ON_USER_DELETED_SUBSCRIBER
    event_name = users_events.USER_DELETED
    event_version = users_events.USER_DELETED_VERSION

    def __init__(self, deps: RealtimeReactionDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await CloseUserSocketsUseCase(
            self._deps.realtime_for(), lambda callback: register_after_commit(session, callback)
        ).execute(_uuid(event.payload["user_id"]), CLOSE_FORBIDDEN)


class _CloseSocketsOnStatusChangedSubscriber(Subscriber):
    """`users.user.status_changed` v2 from `active` to any other status: the user's sockets close
    with 4403 (chats.md §2, §6.2; rubric F20; Decision D-CHT-58)."""

    name = CLOSE_SOCKETS_ON_STATUS_CHANGED_SUBSCRIBER
    event_name = users_events.USER_STATUS_CHANGED
    event_version = users_events.USER_STATUS_CHANGED_VERSION

    def __init__(self, deps: RealtimeReactionDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        if not closes_on_status_change(str(p.get("previous_status")), str(p.get("status"))):
            return
        await CloseUserSocketsUseCase(
            self._deps.realtime_for(), lambda callback: register_after_commit(session, callback)
        ).execute(_uuid(p["user_id"]), CLOSE_FORBIDDEN)


@dataclass(frozen=True)
class RealtimeReactionDeps:
    """What the realtime reactions of story 19-9 build their use cases from (CAP-9)."""

    chats_for: ChatsFor
    memberships_for: MembershipsFor
    blocks_for: BlocksFor
    realtime_for: RealtimeFor
    registry_for: RegistryFor


class _RevokeOnParticipationEndedSubscriber(Subscriber):
    """`participations.participation.ended` v1: `membership_revoked` (BRQ-09 A2, AC4)."""

    name = REVOKE_ON_PARTICIPATION_ENDED_SUBSCRIBER
    event_name = participations_events.PARTICIPATION_ENDED
    event_version = participations_events.PARTICIPATION_ENDED_VERSION

    def __init__(self, deps: RealtimeReactionDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        deps = self._deps
        await RevokeChatMembershipUseCase(
            deps.chats_for(session),
            deps.memberships_for(session),
            deps.realtime_for(),
            deps.registry_for(),
            lambda callback: register_after_commit(session, callback),
        ).execute(_uuid(p["event_id"]), _uuid(p["user_id"]))


class _UnreadOnParticipationJoinedSubscriber(Subscriber):
    """`participations.participation.joined` v1: `unread_changed` to the new member (BRQ-09 R8)."""

    name = UNREAD_ON_PARTICIPATION_JOINED_SUBSCRIBER
    event_name = participations_events.PARTICIPATION_JOINED
    event_version = participations_events.PARTICIPATION_JOINED_VERSION

    def __init__(self, deps: RealtimeReactionDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        deps = self._deps
        await PublishMemberUnreadUseCase(
            deps.chats_for(session),
            deps.memberships_for(session),
            deps.blocks_for(session),
            deps.realtime_for(),
            lambda callback: register_after_commit(session, callback),
        ).execute(_uuid(p["event_id"]), _uuid(p["user_id"]))


class _BlockUnreadSubscriber(Subscriber):
    def __init__(self, deps: RealtimeReactionDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        deps = self._deps
        await PublishBlockerUnreadUseCase(
            deps.chats_for(session),
            deps.memberships_for(session),
            deps.blocks_for(session),
            deps.realtime_for(),
            lambda callback: register_after_commit(session, callback),
        ).execute(_uuid(p["blocker_id"]), _uuid(p["blocked_id"]))


class _UnreadOnBlockCreatedSubscriber(_BlockUnreadSubscriber):
    """`blocks.block.created` v1: `unread_changed` to the blocker (BRQ-09 AC12)."""

    name = UNREAD_ON_BLOCK_CREATED_SUBSCRIBER
    event_name = blocks_events.BLOCK_CREATED
    event_version = blocks_events.BLOCK_CREATED_VERSION


class _UnreadOnBlockRemovedSubscriber(_BlockUnreadSubscriber):
    """`blocks.block.removed` v1: `unread_changed` to the blocker (BRQ-09 AC12)."""

    name = UNREAD_ON_BLOCK_REMOVED_SUBSCRIBER
    event_name = blocks_events.BLOCK_REMOVED
    event_version = blocks_events.BLOCK_REMOVED_VERSION


def realtime_reaction_subscribers(deps: RealtimeReactionDeps) -> tuple[Subscriber, ...]:
    """The socket follows membership, account status and blocks (CAP-9; BRQ-09 A2, AC4, AC12;
    AD-13; rubric F20). Each reads on the delivery's session and pushes through Redis after the
    worker's commit; no process memory is shared with the API."""
    return (
        _RevokeOnParticipationEndedSubscriber(deps),
        _UnreadOnParticipationJoinedSubscriber(deps),
        _CloseSocketsOnStatusChangedSubscriber(deps),
        _CloseSocketsOnUserDeletedSubscriber(deps),
        _UnreadOnBlockCreatedSubscriber(deps),
        _UnreadOnBlockRemovedSubscriber(deps),
    )
