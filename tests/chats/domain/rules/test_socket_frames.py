from uuid import uuid4

import pytest

from app.modules.chats.domain.rules.socket_frames import FrameRoute, frame_target


@pytest.mark.parametrize("frame_type", ["message_created", "message_removed", "chat_state_changed"])
def test_a_chat_frame_targets_its_chat(frame_type: str) -> None:
    chat_id = uuid4()

    target = frame_target({"type": frame_type, "chat_id": str(chat_id)})

    assert (target.route, target.key, target.ends_subscription) == (
        FrameRoute.CHAT,
        chat_id,
        False,
    )


def test_membership_revoked_ends_the_subscription() -> None:
    chat_id = uuid4()

    target = frame_target({"type": "membership_revoked", "chat_id": str(chat_id)})

    assert (target.route, target.key, target.ends_subscription) == (
        FrameRoute.CHAT,
        chat_id,
        True,
    )


def test_unread_changed_targets_every_socket_of_the_user() -> None:
    target = frame_target({"type": "unread_changed", "chat_id": str(uuid4())})

    assert target.route is FrameRoute.USER


def test_read_marker_updated_targets_the_request() -> None:
    request_id = uuid4()

    target = frame_target({"type": "read_marker_updated", "request_id": str(request_id)})

    assert (target.route, target.key) == (FrameRoute.ANSWER, request_id)


@pytest.mark.parametrize(
    "frame",
    [
        {"type": "message_created", "chat_id": "not-a-uuid"},
        {"type": "message_created"},
        {"type": "read_marker_updated", "request_id": None},
        {"type": "message_ack", "request_id": str(uuid4())},
        {"type": "surprise"},
        {},
    ],
)
def test_an_unknown_or_malformed_frame_is_dropped(frame: dict[str, object]) -> None:
    assert frame_target(frame).route is FrameRoute.DROP
