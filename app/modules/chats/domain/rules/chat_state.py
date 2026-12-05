"""The chat state machine of chats.md §3 (BRQ-09 R1, R3, A3, 4.6; BRQ-13 A6; AD-16 T1, T4-T8).

Each transition returns the changed chat, or None when the event changes nothing, so a
redelivered or stale event is a no-op.
"""

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Final

from app.modules.chats.domain.entities import Chat
from app.modules.chats.domain.enums import ChatState

OPEN_AFTER_END: Final = timedelta(days=7)  # BRQ-09 R3
OPEN_AFTER_CANCELLATION: Final = timedelta(hours=48)  # BRQ-09 A3

# Event states in which the chat of an ever-published event is frozen (AD-16 T5, T6; an
# unpublished event is a draft, and a resubmitted one stays frozen in review until published).
FROZEN_EVENT_STATES: Final = frozenset({"draft", "under_review", "hidden"})


def compute_read_only_at(event_end_at: datetime, cancelled_at: datetime | None) -> datetime:
    """`cancelled_at + 48 h` when cancelled, else `event_end_at + 7 days` (chats.md §2)."""
    if cancelled_at is not None:
        return cancelled_at + OPEN_AFTER_CANCELLATION
    return event_end_at + OPEN_AFTER_END


def freeze(chat: Chat, at: datetime) -> Chat | None:
    """Event unpublished or hidden: read-only with `frozen_at` (BRQ-13 A6)."""
    if chat.state == ChatState.DELETED or chat.frozen_at is not None:
        return None
    if chat.state == ChatState.OPEN:
        return replace(chat, state=ChatState.READ_ONLY, frozen_at=at, read_only_since=at)
    return replace(chat, frozen_at=at)


def resume(chat: Chat, now: datetime) -> Chat | None:
    """Event published again (`is_resume`): unfreeze; the chat opens again unless `read_only_at`
    has passed, in which case it stays read-only for time (Decision D-CHT-6)."""
    if chat.state == ChatState.DELETED or chat.frozen_at is None:
        return None
    if chat.read_only_at > now:
        return replace(chat, state=ChatState.OPEN, frozen_at=None, read_only_since=None)
    return replace(chat, frozen_at=None)


def change_end(chat: Chat, event_end_at: datetime, now: datetime) -> Chat | None:
    """Event end moved: recompute `read_only_at`; a chat closed for time opens again when the new
    `read_only_at` is in the future (chats.md §3, Decision D-19)."""
    if chat.state == ChatState.DELETED or chat.event_end_at == event_end_at:
        return None
    read_only_at = compute_read_only_at(event_end_at, chat.cancelled_at)
    changed = replace(chat, event_end_at=event_end_at, read_only_at=read_only_at)
    if chat.state == ChatState.READ_ONLY and chat.frozen_at is None and read_only_at > now:
        return replace(changed, state=ChatState.OPEN, read_only_since=None)
    return changed


def cancel(chat: Chat, cancelled_at: datetime) -> Chat | None:
    """Event cancelled: members may talk for 48 hours more (BRQ-09 A3). A chat read-only for
    time or frozen stays read-only."""
    if chat.state == ChatState.DELETED or chat.cancelled_at is not None:
        return None
    return replace(
        chat,
        cancelled_at=cancelled_at,
        read_only_at=compute_read_only_at(chat.event_end_at, cancelled_at),
    )


def delete(chat: Chat, deleted_at: datetime) -> Chat | None:
    """End of event data retention (BRQ-09 4.6, R3)."""
    if chat.state == ChatState.DELETED:
        return None
    return replace(chat, state=ChatState.DELETED, deleted_at=deleted_at)
