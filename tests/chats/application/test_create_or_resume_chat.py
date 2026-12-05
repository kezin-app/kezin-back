"""`events.event.published` → create once, resume, and the reconciliation of out-of-order
deliveries (BRQ-09 R1; BRQ-13 A6; AD-16 T1, T7; Decision D-CHT-7)."""

import asyncio
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from app.modules.chats.application.dto import ChatPublishOutcome, PublishedEvent
from app.modules.chats.application.use_cases.create_or_resume_chat import (
    CreateOrResumeChatUseCase,
)
from app.modules.chats.domain.enums import ChatState, SystemEvent
from app.modules.chats.domain.rules.chat_state import freeze
from tests.chats.fakes import (
    NOW,
    FakeEventReader,
    FakeOutbox,
    InMemoryChatRepository,
    make_facts,
)


def _published(
    event_id: UUID | None = None,
    *,
    is_resume: bool = False,
    end_at: datetime = NOW + timedelta(days=2),
) -> PublishedEvent:
    return PublishedEvent(
        event_id=event_id or uuid4(),
        organizer_id=uuid4(),
        end_at=end_at,
        published_at=NOW - timedelta(minutes=1),
        is_resume=is_resume,
    )


def _run(
    chats: InMemoryChatRepository,
    events: FakeEventReader,
    outbox: FakeOutbox,
    published: PublishedEvent,
    now: datetime = NOW,
) -> ChatPublishOutcome:
    use_case = CreateOrResumeChatUseCase(chats, events, outbox, clock=lambda: now)
    return asyncio.run(use_case.execute(published))


def test_the_first_publication_creates_one_chat_and_a_redelivery_changes_nothing() -> None:
    chats, outbox = InMemoryChatRepository(), FakeOutbox()
    published = _published()

    assert _run(chats, FakeEventReader(), outbox, published) == ChatPublishOutcome.CREATED
    assert _run(chats, FakeEventReader(), outbox, published) == ChatPublishOutcome.UNCHANGED

    chat = chats.chats[published.event_id]
    assert (chat.state, chat.organizer_id, chat.event_end_at) == (
        ChatState.OPEN,
        published.organizer_id,
        published.end_at,
    )
    assert chat.read_only_at == published.end_at + timedelta(days=7)
    assert chat.created_at == published.published_at
    assert [e.name for e in outbox.events] == ["chats.chat.created"]
    assert outbox.events[0].payload["event_id"] == published.event_id


def test_a_new_chat_starts_from_the_current_event_end_cancellation_and_freeze() -> None:
    chats, outbox = InMemoryChatRepository(), FakeOutbox()
    published = _published()
    current_end = published.end_at + timedelta(hours=5)
    events = FakeEventReader(
        {
            published.event_id: make_facts(
                published.event_id,
                state="cancelled",
                end_at=current_end,
                cancelled_at=NOW - timedelta(hours=1),
            )
        }
    )

    assert _run(chats, events, outbox, published) == ChatPublishOutcome.CREATED

    chat = chats.chats[published.event_id]
    assert chat.event_end_at == current_end
    assert chat.read_only_at == NOW + timedelta(hours=47)
    assert [m.system_event for m in chats.messages] == [SystemEvent.EVENT_CANCELLED]

    hidden = _published()
    events.events[hidden.event_id] = make_facts(hidden.event_id, state="hidden")
    _run(chats, events, outbox, hidden)
    assert chats.chats[hidden.event_id].frozen_at == NOW
    assert chats.chats[hidden.event_id].state == ChatState.READ_ONLY


def test_a_resume_unfreezes_and_a_stale_resume_is_skipped() -> None:
    chats, outbox = InMemoryChatRepository(), FakeOutbox()
    published = _published()
    events = FakeEventReader({published.event_id: make_facts(published.event_id)})
    _run(chats, events, outbox, published)
    frozen = freeze(chats.chats[published.event_id], NOW)
    assert frozen is not None
    chats.chats[published.event_id] = frozen

    events.events[published.event_id] = make_facts(published.event_id, state="hidden")
    resume = _published(published.event_id, is_resume=True)
    assert _run(chats, events, outbox, resume) == ChatPublishOutcome.UNCHANGED

    events.events[published.event_id] = make_facts(published.event_id)
    assert _run(chats, events, outbox, resume) == ChatPublishOutcome.RESUMED
    assert chats.chats[published.event_id].state == ChatState.OPEN
    assert [e.name for e in outbox.events] == ["chats.chat.created"]


def test_a_late_resume_of_a_cancelled_or_completed_event_still_unfreezes() -> None:
    for state in ("cancelled", "completed"):
        chats, outbox = InMemoryChatRepository(), FakeOutbox()
        published = _published()
        _run(chats, FakeEventReader(), outbox, published)
        frozen = freeze(chats.chats[published.event_id], NOW)
        assert frozen is not None
        chats.chats[published.event_id] = frozen
        events = FakeEventReader({published.event_id: make_facts(published.event_id, state=state)})

        resume = _published(published.event_id, is_resume=True)
        assert _run(chats, events, outbox, resume) == ChatPublishOutcome.RESUMED
        assert chats.chats[published.event_id].frozen_at is None


def test_a_publication_without_resume_never_unfreezes() -> None:
    chats, outbox = InMemoryChatRepository(), FakeOutbox()
    published = _published()
    _run(chats, FakeEventReader(), outbox, published)
    frozen = freeze(chats.chats[published.event_id], NOW)
    assert frozen is not None
    chats.chats[published.event_id] = frozen

    assert _run(chats, FakeEventReader(), outbox, published) == ChatPublishOutcome.UNCHANGED
    assert chats.chats[published.event_id].frozen_at == NOW
