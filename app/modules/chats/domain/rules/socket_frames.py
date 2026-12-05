"""Which socket of a user gets a published server frame (chats.yaml `chats_connect_socket`;
AD-13; Decision D-CHT-42).

Frames are published per user on `chats:user:{user_id}`; every socket of the user hears them.
- Chat frames reach only the sockets subscribed to the frame's chat; `membership_revoked` also
  ends that subscription.
- `unread_changed` reaches every socket of the user, subscribed or not (BRQ-09 R8, AC12).
- An answer frame (`read_marker_updated`) reaches only the socket whose request it answers
  (Decision D-CHT-28 of 19-6).
- Any other type is dropped.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final
from uuid import UUID


class FrameRoute(StrEnum):
    CHAT = "chat"
    USER = "user"
    ANSWER = "answer"
    DROP = "drop"


CHAT_FRAME_TYPES: Final = frozenset(
    {"message_created", "message_removed", "chat_state_changed", "membership_revoked"}
)
USER_FRAME_TYPES: Final = frozenset({"unread_changed"})
ANSWER_FRAME_TYPES: Final = frozenset({"read_marker_updated"})
ENDS_SUBSCRIPTION_TYPES: Final = frozenset({"membership_revoked"})


@dataclass(frozen=True)
class FrameTarget:
    route: FrameRoute
    key: UUID | None = None  # the chat of a chat frame, the request of an answer frame
    ends_subscription: bool = False


def _uuid(value: Any) -> UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def frame_target(frame: Mapping[str, Any]) -> FrameTarget:
    frame_type = frame.get("type")
    if not isinstance(frame_type, str):
        return FrameTarget(FrameRoute.DROP)
    if frame_type in CHAT_FRAME_TYPES:
        chat_id = _uuid(frame.get("chat_id"))
        if chat_id is None:
            return FrameTarget(FrameRoute.DROP)
        return FrameTarget(
            FrameRoute.CHAT, chat_id, ends_subscription=frame_type in ENDS_SUBSCRIPTION_TYPES
        )
    if frame_type in USER_FRAME_TYPES:
        return FrameTarget(FrameRoute.USER)
    if frame_type in ANSWER_FRAME_TYPES:
        request_id = _uuid(frame.get("request_id"))
        if request_id is None:
            return FrameTarget(FrameRoute.DROP)
        return FrameTarget(FrameRoute.ANSWER, request_id)
    return FrameTarget(FrameRoute.DROP)
