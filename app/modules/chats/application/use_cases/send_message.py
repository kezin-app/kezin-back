import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.common.clock import Clock, utc_now
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.people import PersonReader, PersonRefValue
from app.common.events.outbox import EventOutbox
from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.common.idempotency.completion import IdempotencyCompletion
from app.modules.chats.application.dto import ChatUserMessageDto, SendMessageCommand
from app.modules.chats.application.mappers.chat_message_mapper import (
    message_created_frame,
    send_message_body,
    unread_changed_frame,
)
from app.modules.chats.application.operations.resolve_chat_role_operation import (
    resolve_chat_role,
)
from app.modules.chats.domain.entities import Chat, ChatMessage
from app.modules.chats.domain.enums import ChatMemberRole, MessageKind, MessageStatus
from app.modules.chats.domain.events import message_sent_event
from app.modules.chats.domain.exceptions import ChatRateLimitedError, ChatReadOnlyError
from app.modules.chats.domain.interfaces.repositories import ChatRepository, UnitOfWork
from app.modules.chats.domain.interfaces.stores import ChatRealtimeStore, RealtimeFrame
from app.modules.chats.domain.rules.chat_view import is_writable, require_served_chat
from app.modules.chats.domain.rules.message_order import next_message_created_at
from app.modules.chats.domain.rules.message_text import (
    contains_link,
    message_preview,
    normalize_message_text,
)
from app.modules.chats.domain.rules.send_rate import fallback_retry_at

logger = logging.getLogger(__name__)

# The first request answers 201; the response is stored as 200, so a replay with the same key
# answers 200 with the same body (chats.yaml; Decision D-CHT-22).
REPLAY_STATUS = 200


@dataclass(frozen=True)
class SendRateLimit:
    """`chat_messages_per_minute` within `window`, then `pause` (chats.md §2; BRQ-09 A6)."""

    limit: int
    window: timedelta
    pause: timedelta


class SendMessageUseCase:
    """`chats_send_message` (chats.yaml; BRQ-09 S1 steps 2-3, A3-A7, R2-R4, AC1, AC5-AC7; AD-13;
    chats-design "Send order").

    The `Idempotency-Key` was claimed by the common dependency in this transaction; a replay never
    reaches the use case. One clock reading. Order and locks:
    1. the chat row lock (the per-chat lock of D-19), then `CHAT_NOT_FOUND`, membership
       (`CHAT_MEMBERS_ONLY`), `CHAT_READ_ONLY` and the text (`CHAT_MESSAGE_INVALID_LENGTH`);
    2. the Redis send limit (`CHAT_RATE_LIMITED` with `retry_at`; database fallback D-CHT-4);
    3. the message at `max(now, previous + 1 µs)`, presence (D-CHT-3) and `chats.message.sent`
       with `offline_recipient_ids`, the idempotent response, one commit (adversary F13);
    4. after the commit, the Redis fan-out to the members who did not block the author. A
       fan-out failure is logged and never fails the stored send (Decision D-CHT-24).
    No message text is logged.
    """

    def __init__(
        self,
        chats: ChatRepository,
        memberships: EventMembershipReader,
        blocks: BlockReader,
        people: PersonReader,
        realtime: ChatRealtimeStore,
        outbox: EventOutbox,
        unit_of_work: UnitOfWork,
        rate_limit: SendRateLimit,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._chats = chats
        self._memberships = memberships
        self._blocks = blocks
        self._people = people
        self._realtime = realtime
        self._outbox = outbox
        self._unit_of_work = unit_of_work
        self._rate_limit = rate_limit
        self._clock = clock

    async def execute(
        self, author_id: UUID, command: SendMessageCommand, completion: IdempotencyCompletion
    ) -> dict[str, Any]:
        """Returns the `ChatSendMessageResponse` JSON, answered with 201."""
        now = self._clock()
        chat = require_served_chat(await self._chats.get_chat(command.chat_id, for_update=True))
        role = await resolve_chat_role(chat, author_id, self._memberships)
        if not is_writable(chat):
            raise ChatReadOnlyError()
        text = normalize_message_text(command.text)
        await self._check_send_rate(author_id, now)

        previous = await self._chats.get_last_message_created_at(chat.id)
        message = ChatMessage(
            id=uuid4(),
            chat_id=chat.id,
            kind=MessageKind.USER,
            author_id=author_id,
            system_event=None,
            text=text,
            contains_link=contains_link(text),
            client_message_id=command.client_message_id,
            status=MessageStatus.SENT,
            created_at=next_message_created_at(previous, now),
        )
        await self._chats.add_message(message)
        others = await self._other_members(chat, author_id)
        present = await self._present(chat.id, others, now)
        await self._outbox.emit(
            message_sent_event(
                message,
                event_id=chat.event_id,
                author_id=author_id,
                preview=message_preview(text),
                offline_recipient_ids=[user for user in others if user not in present],
            )
        )
        view = ChatUserMessageDto(
            message_id=message.id,
            chat_id=chat.id,
            author=await self._author(author_id),
            author_is_organizer=role == ChatMemberRole.ORGANIZER,
            is_own=True,
            text=text,
            contains_link=message.contains_link,
            created_at=message.created_at,
        )
        stored = await completion.record(
            REPLAY_STATUS, send_message_body(command.client_message_id, view)
        )
        await self._unit_of_work.commit()

        await self._fan_out(chat, view, others)
        return dict(stored.body)

    async def _check_send_rate(self, author_id: UUID, now: datetime) -> None:
        limit = self._rate_limit
        try:
            retry_at = await self._realtime.hit_send_rate(
                author_id, now=now, limit=limit.limit, window=limit.window, pause=limit.pause
            )
        except DependencyUnavailableError:
            logger.warning("chat_send_rate_fallback dependency=redis author_id=%s", author_id)
            recent = await self._chats.list_author_message_times_since(
                author_id, now - limit.window
            )
            retry_at = fallback_retry_at(recent, limit=limit.limit, window=limit.window)
        if retry_at is not None:
            raise ChatRateLimitedError(retry_at)

    async def _other_members(self, chat: Chat, author_id: UUID) -> list[UUID]:
        """The Organizer and the going participants, without the author, in a stable order."""
        members = {chat.organizer_id, *await self._memberships.list_joined_user_ids(chat.event_id)}
        members.discard(author_id)
        return sorted(members)

    async def _present(
        self, chat_id: UUID, others: Sequence[UUID], now: datetime
    ) -> frozenset[UUID]:
        """Members with a live socket on this chat; with Redis down nobody is, so every other
        member gets N9 (D-CHT-3)."""
        try:
            return await self._realtime.list_present_user_ids(chat_id, others, now=now)
        except DependencyUnavailableError:
            logger.warning("chat_presence_unavailable dependency=redis chat_id=%s", chat_id)
            return frozenset()

    async def _author(self, author_id: UUID) -> PersonRefValue:
        refs = await self._people.get_person_refs([author_id])
        author = refs.get(author_id)
        if author is None:
            raise InvalidDependencyStateError("users")
        return author

    async def _fan_out(self, chat: Chat, view: ChatUserMessageDto, others: Sequence[UUID]) -> None:
        """`message_created` to the author's devices and to every member who did not block the
        author, `unread_changed` to those of them with a live socket (BRQ-09 AC1, AC7, R4, R8).
        The message is committed: a failure here only loses the live push, and clients re-sync
        from history (chats.md §2)."""
        try:
            frames = await self._frames(chat, view, others)
            await self._realtime.publish(frames)
        except DependencyUnavailableError:
            logger.warning(
                "chat_fan_out_failed dependency=redis chat_id=%s message_id=%s",
                chat.id,
                view.message_id,
            )
        except Exception:
            logger.exception(
                "chat_fan_out_failed chat_id=%s message_id=%s", chat.id, view.message_id
            )

    async def _frames(
        self, chat: Chat, view: ChatUserMessageDto, others: Sequence[UUID]
    ) -> list[RealtimeFrame]:
        author_id = view.author.user_id
        blocked = await self._blocks.has_blocked_batch([(user, author_id) for user in others])
        recipients = [user for user in others if (user, author_id) not in blocked]
        frames = [
            RealtimeFrame(user, message_created_frame(view, user))
            for user in (author_id, *recipients)
        ]
        for user in sorted(await self._realtime.list_connected_user_ids(recipients)):
            frames.append(
                RealtimeFrame(
                    user,
                    unread_changed_frame(chat.id, chat.event_id, await self._unread(chat, user)),
                )
            )
        return frames

    async def _unread(self, chat: Chat, user_id: UUID) -> int:
        """The chats.md §2 unread formula for one member."""
        marker = await self._chats.get_read_marker(chat.id, user_id)
        return await self._chats.count_unread_messages(
            chat.id,
            user_id,
            marker.last_read_created_at if marker else None,
            await self._blocks.get_blocked_ids(user_id),
        )
