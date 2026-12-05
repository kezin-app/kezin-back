"""How a moderation action changes a chat message (chats.md §3 message states; BRQ-09 S2 step 3,
A11, AC10; BRQ-13 A10).

`hide_content` hides a sent message at triage; `remove_content` removes a sent or hidden one (an
upheld decision); a `restore` brings back the message only while it is still in the state the
reverted action left it in. Anything else changes nothing, so a redelivered or a stale action is
a no-op (Decision D-CHT-35).
"""

from enum import StrEnum

from app.modules.chats.domain.enums import MessageKind, MessageStatus


class MessageModerationKind(StrEnum):
    """The moderation actions chats applies to a message (`reports.moderation_action.*`)."""

    HIDE = "hide_content"
    REMOVE = "remove_content"


_APPLIED_FROM = {
    MessageModerationKind.HIDE: frozenset({MessageStatus.SENT}),
    MessageModerationKind.REMOVE: frozenset(
        {MessageStatus.SENT, MessageStatus.HIDDEN_PENDING_REVIEW}
    ),
}
_APPLIED_TO = {
    MessageModerationKind.HIDE: MessageStatus.HIDDEN_PENDING_REVIEW,
    MessageModerationKind.REMOVE: MessageStatus.REMOVED_BY_MODERATOR,
}


def status_after_action(
    kind: MessageKind, status: MessageStatus, action: MessageModerationKind
) -> MessageStatus | None:
    """The status after the action, or None when the action does not apply. A system message
    is never moderated."""
    if kind != MessageKind.USER or status not in _APPLIED_FROM[action]:
        return None
    return _APPLIED_TO[action]


def status_after_restore(
    kind: MessageKind, status: MessageStatus, reverted: MessageModerationKind
) -> MessageStatus | None:
    """`sent` when the message is still in the state the reverted action set, else None."""
    if kind != MessageKind.USER or status != _APPLIED_TO[reverted]:
        return None
    return MessageStatus.SENT


def removal_visibility(status: MessageStatus) -> str:
    """`visibility` of `chats.message.removed` and of the `message_removed` frame."""
    return "hidden" if status == MessageStatus.HIDDEN_PENDING_REVIEW else status.value
