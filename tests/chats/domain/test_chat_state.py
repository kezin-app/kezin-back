"""The chat state machine (chats.md §3; BRQ-09 R3, A3; BRQ-13 A6; AD-16 T4-T8)."""

from datetime import timedelta

from app.modules.chats.domain.enums import ChatState
from app.modules.chats.domain.rules.chat_state import (
    cancel,
    change_end,
    compute_read_only_at,
    delete,
    freeze,
    resume,
)
from tests.chats.fakes import NOW, make_chat


def test_read_only_at_is_end_plus_7_days_or_cancellation_plus_48_hours() -> None:
    assert compute_read_only_at(NOW, None) == NOW + timedelta(days=7)
    assert compute_read_only_at(NOW, NOW - timedelta(days=1)) == NOW + timedelta(days=1)


def test_freeze_makes_an_open_chat_read_only_once() -> None:
    frozen = freeze(make_chat(), NOW)

    assert frozen is not None
    assert (frozen.state, frozen.frozen_at, frozen.read_only_since) == (
        ChatState.READ_ONLY,
        NOW,
        NOW,
    )
    assert freeze(frozen, NOW + timedelta(hours=1)) is None


def test_freeze_of_a_chat_read_only_for_time_keeps_its_read_only_since() -> None:
    closed = make_chat(state=ChatState.READ_ONLY, read_only_since=NOW - timedelta(days=1))

    frozen = freeze(closed, NOW)

    assert frozen is not None
    assert (frozen.frozen_at, frozen.read_only_since) == (NOW, NOW - timedelta(days=1))


def test_resume_opens_the_chat_before_read_only_at() -> None:
    frozen = freeze(make_chat(), NOW)
    assert frozen is not None

    resumed = resume(frozen, NOW + timedelta(hours=1))

    assert resumed is not None
    assert (resumed.state, resumed.frozen_at, resumed.read_only_since) == (
        ChatState.OPEN,
        None,
        None,
    )
    assert resume(resumed, NOW) is None


def test_resume_after_read_only_at_unfreezes_but_keeps_the_chat_read_only() -> None:
    frozen = freeze(make_chat(read_only_at=NOW + timedelta(hours=1)), NOW)
    assert frozen is not None

    resumed = resume(frozen, NOW + timedelta(hours=2))

    assert resumed is not None
    assert (resumed.state, resumed.frozen_at, resumed.read_only_since) == (
        ChatState.READ_ONLY,
        None,
        NOW,
    )


def test_a_later_end_recomputes_read_only_at_and_reopens_a_chat_closed_for_time() -> None:
    closed = make_chat(
        event_end_at=NOW - timedelta(days=8),
        state=ChatState.READ_ONLY,
        read_only_since=NOW - timedelta(days=1),
    )

    moved = change_end(closed, NOW - timedelta(days=6), NOW)

    assert moved is not None
    assert moved.read_only_at == NOW + timedelta(days=1)
    assert (moved.state, moved.read_only_since) == (ChatState.OPEN, None)
    assert change_end(moved, NOW - timedelta(days=6), NOW) is None


def test_an_end_change_does_not_reopen_a_frozen_chat_or_one_still_past_read_only_at() -> None:
    frozen = freeze(make_chat(), NOW)
    assert frozen is not None
    moved = change_end(frozen, NOW + timedelta(days=3), NOW)
    assert moved is not None and moved.state == ChatState.READ_ONLY

    closed = make_chat(event_end_at=NOW - timedelta(days=10), state=ChatState.READ_ONLY)
    still = change_end(closed, NOW - timedelta(days=9), NOW)
    assert still is not None and still.state == ChatState.READ_ONLY


def test_an_end_change_of_a_cancelled_chat_keeps_the_cancellation_time() -> None:
    cancelled = cancel(make_chat(), NOW)
    assert cancelled is not None

    moved = change_end(cancelled, NOW + timedelta(days=5), NOW)

    assert moved is not None and moved.read_only_at == NOW + timedelta(hours=48)


def test_cancel_applies_once_and_deleted_chats_never_change() -> None:
    chat = make_chat()
    cancelled = cancel(chat, NOW)
    assert cancelled is not None
    assert (cancelled.cancelled_at, cancelled.read_only_at, cancelled.state) == (
        NOW,
        NOW + timedelta(hours=48),
        ChatState.OPEN,
    )
    assert cancel(cancelled, NOW + timedelta(minutes=1)) is None

    deleted = delete(chat, NOW)
    assert deleted is not None and (deleted.state, deleted.deleted_at) == (ChatState.DELETED, NOW)
    for transition in (
        delete(deleted, NOW),
        freeze(deleted, NOW),
        resume(deleted, NOW),
        cancel(deleted, NOW),
        change_end(deleted, NOW + timedelta(days=1), NOW),
    ):
        assert transition is None
