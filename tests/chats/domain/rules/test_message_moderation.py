"""The message moderation transitions (chats.md §3; BRQ-09 S2, A11, AC10; BRQ-13 A10;
Decision D-CHT-35)."""

import pytest

from app.modules.chats.domain.enums import MessageKind, MessageStatus
from app.modules.chats.domain.rules.message_moderation import (
    MessageModerationKind,
    removal_visibility,
    status_after_action,
    status_after_restore,
)

HIDE = MessageModerationKind.HIDE
REMOVE = MessageModerationKind.REMOVE
SENT = MessageStatus.SENT
HIDDEN = MessageStatus.HIDDEN_PENDING_REVIEW
REMOVED = MessageStatus.REMOVED_BY_MODERATOR


@pytest.mark.parametrize(
    ("status", "action", "expected"),
    [
        (SENT, HIDE, HIDDEN),
        (HIDDEN, HIDE, None),
        (REMOVED, HIDE, None),
        (SENT, REMOVE, REMOVED),
        (HIDDEN, REMOVE, REMOVED),
        (REMOVED, REMOVE, None),
    ],
)
def test_an_action_applies_only_from_its_allowed_states(
    status: MessageStatus, action: MessageModerationKind, expected: MessageStatus | None
) -> None:
    assert status_after_action(MessageKind.USER, status, action) is expected


@pytest.mark.parametrize(
    ("status", "reverted", "expected"),
    [
        (HIDDEN, HIDE, SENT),
        (REMOVED, REMOVE, SENT),
        (SENT, HIDE, None),
        (SENT, REMOVE, None),
        (REMOVED, HIDE, None),
        (HIDDEN, REMOVE, None),
    ],
)
def test_a_restore_applies_only_while_the_reverted_action_still_holds(
    status: MessageStatus, reverted: MessageModerationKind, expected: MessageStatus | None
) -> None:
    assert status_after_restore(MessageKind.USER, status, reverted) is expected


def test_a_system_message_is_never_moderated() -> None:
    assert status_after_action(MessageKind.SYSTEM, SENT, HIDE) is None
    assert status_after_action(MessageKind.SYSTEM, SENT, REMOVE) is None
    assert status_after_restore(MessageKind.SYSTEM, HIDDEN, HIDE) is None


def test_the_visibility_names_the_contract_values() -> None:
    assert removal_visibility(HIDDEN) == "hidden"
    assert removal_visibility(REMOVED) == "removed_by_moderator"
