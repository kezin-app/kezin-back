"""The reports moderation actions on events, the 24 h auto-approval and the moderation target
reader (events.md §6.2; BRQ-04 S4, S5.5, A11, A13, A15, R10, AC9, AC10, AC12; BRQ-13 A1, A6, A10).

Reports payloads follow `_events.md` (`reports.moderation_action.applied` v3 and `reverted` v2);
the events consumed here arrive through the real subscribers."""

import asyncio
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.common.events.envelope import EventEnvelope
from app.core.dependencies import build_module_jobs, build_subscribers
from app.core.outbox.models import OutboxEventModel
from app.modules.events.domain.enums import EventState, EventType
from app.modules.events.infrastructure.persistence.sqlalchemy_event_lifecycle_repository import (
    SqlAlchemyEventLifecycleRepository,
)
from app.modules.events.infrastructure.persistence.sqlalchemy_models import (
    EventModel,
    EventStateTransitionModel,
)
from app.modules.events.public.moderation_target_reader import EventsModerationTargetReader
from tests.events.integration.support import HIDDEN_KEYS
from tests.factories.events import make_photo, seed_event

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
AT = datetime.now(UTC)
APPLY = "events.apply_moderation_action"
REVERT = "events.revert_moderation_action"
JOB = "events.auto_approve_overdue_reviews"
APPLIED_KEYS = {
    "action_id", "case_id", "group_id", "actor_kind", "action_type", "restriction_kind",
    "target_type", "target_id", "subject_user_id", "expected_target_state", "review_round",
    "rule_code", "severity", "is_interim", "is_suspected_minor", "starts_at", "ends_at",
    "appeal_until", "occurred_at",
}  # fmt: skip


def _run(maker: SessionMaker, scenario: Callable[[Any], Coroutine[Any, Any, Any]]) -> Any:
    async def runner() -> Any:
        engine = create_async_engine(maker.kw["bind"].url, poolclass=NullPool)
        try:
            return await scenario(engine)
        finally:
            await engine.dispose()

    return asyncio.run(runner())


def _envelope(name: str, version: int, payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=version,
        occurred_at=AT,
        aggregate_type="moderation_action",
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=payload,
    )


def _applied(event_id: UUID, action: str, **overrides: Any) -> EventEnvelope:
    payload: dict[str, Any] = {
        "action_id": str(uuid4()),
        "case_id": str(uuid4()),
        "group_id": None,
        "actor_kind": "staff",
        "action_type": action,
        "restriction_kind": None,
        "target_type": "event",
        "target_id": str(event_id),
        "subject_user_id": None,
        "expected_target_state": None,
        "review_round": None,
        "rule_code": "P7",
        "severity": "high",
        "is_interim": False,
        "is_suspected_minor": False,
        "starts_at": AT.isoformat(),
        "ends_at": None,
        "appeal_until": None,
        "occurred_at": AT.isoformat(),
    }
    payload.update(overrides)
    return _envelope("reports.moderation_action.applied", 3, payload)


def _reverted(event_id: UUID, action: str) -> EventEnvelope:
    return _envelope(
        "reports.moderation_action.reverted",
        2,
        {
            "action_id": str(uuid4()),
            "reverted_action_id": str(uuid4()),
            "reverted_action_type": action,
            "restriction_kind": None,
            "target_type": "event",
            "target_id": str(event_id),
            "subject_user_id": None,
            "lift_reason": "moderator_lifted",
            "occurred_at": AT.isoformat(),
        },
    )


async def _deliver(engine: Any, name: str, envelope: EventEnvelope) -> None:
    subscriber = {item.name: item for item in build_subscribers()}[name]
    async with AsyncSession(engine) as session:
        await subscriber.handle(envelope, session)
        await session.commit()


async def _seed(engine: Any, **options: Any) -> UUID:
    start = datetime.now(UTC) + timedelta(days=3)
    options.setdefault("start_at", start)
    options.setdefault("end_at", options["start_at"] + timedelta(hours=3))
    async with AsyncSession(engine, expire_on_commit=False) as session:
        event = await seed_event(session, **options)
        await session.commit()
        return event.id


async def _row(engine: Any, event_id: UUID) -> EventModel:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        return (
            await session.execute(select(EventModel).where(EventModel.id == event_id))
        ).scalar_one()


async def _outbox(engine: Any, event_id: UUID) -> list[tuple[str, dict[str, Any]]]:
    async with AsyncSession(engine) as session:
        rows = await session.execute(
            select(OutboxEventModel)
            .where(OutboxEventModel.payload["event_id"].astext == str(event_id))
            .order_by(OutboxEventModel.occurred_at, OutboxEventModel.aggregate_seq)
        )
        # Job requests (participations' start job and promotion) are not events of the event.
        return [
            (row.name, dict(row.payload))
            for row in rows.scalars()
            if not row.name.startswith("job:")
        ]


async def _history(engine: Any, event_id: UUID) -> list[tuple[str | None, str, str]]:
    async with AsyncSession(engine) as session:
        rows = await session.execute(
            select(EventStateTransitionModel)
            .where(EventStateTransitionModel.event_id == event_id)
            .order_by(EventStateTransitionModel.created_at, EventStateTransitionModel.id)
        )
        return [(row.from_state, row.to_state, row.actor_kind) for row in rows.scalars()]


def test_the_applied_payload_the_subscriber_reads_is_the_contract_payload() -> None:
    envelope = _applied(uuid4(), "approve_event")

    assert set(envelope.payload) == APPLIED_KEYS


def test_an_approval_of_the_open_round_publishes_and_a_repeat_is_rejected_as_applied(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario(engine: Any) -> Any:
        event_id = await _seed(engine, state=EventState.UNDER_REVIEW, ever_published=False)
        approve = _applied(
            event_id, "approve_event", expected_target_state="under_review", review_round=1
        )
        await _deliver(engine, APPLY, approve)
        await _deliver(engine, APPLY, _envelope(approve.name, 3, dict(approve.payload)))
        return (
            event_id,
            await _row(engine, event_id),
            await _outbox(engine, event_id),
            await _history(engine, event_id),
        )

    event_id, row, outbox, history = _run(integration_session_maker, scenario)

    assert (row.state, row.post_review_flagged) == ("published", False)
    names = [name for name, _ in outbox]
    assert names == ["events.event.published", "events.moderation_action.rejected"]
    assert outbox[0][1]["via"] == "review_approved"
    assert outbox[1][1]["reason"] == "already_applied"
    assert history[-1] == ("under_review", "published", "moderator")


def test_an_action_for_another_round_or_state_is_rejected_and_changes_nothing(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario(engine: Any) -> Any:
        event_id = await _seed(engine, state=EventState.UNDER_REVIEW, ever_published=False)
        await _deliver(
            engine,
            APPLY,
            _applied(
                event_id, "approve_event", expected_target_state="under_review", review_round=7
            ),
        )
        await _deliver(
            engine, APPLY, _applied(event_id, "unpublish_event", expected_target_state="published")
        )
        return await _row(engine, event_id), await _outbox(engine, event_id)

    row, outbox = _run(integration_session_maker, scenario)

    assert row.state == "under_review"
    assert [(name, payload["reason"]) for name, payload in outbox] == [
        ("events.moderation_action.rejected", "review_round_changed"),
        ("events.moderation_action.rejected", "state_changed"),
    ]
    assert outbox[0][1]["current_state"] == "under_review"


def test_a_decline_returns_the_event_to_a_draft_with_a_reason(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario(engine: Any) -> Any:
        event_id = await _seed(engine, state=EventState.UNDER_REVIEW, ever_published=False)
        await _deliver(
            engine,
            APPLY,
            _applied(
                event_id, "decline_event", expected_target_state="under_review", review_round=1
            ),
        )
        return await _row(engine, event_id), await _outbox(engine, event_id)

    row, outbox = _run(integration_session_maker, scenario)

    assert (row.state, row.first_published_at) == ("draft", None)
    assert row.return_reason and "P7" in row.return_reason
    ((name, payload),) = outbox
    assert name == "events.event.review_declined"
    assert set(payload) == {
        "event_id", "organizer_id", "type", "occurred_at", "reason", "rule_code", "actor_id",
        "case_id",
    }  # fmt: skip
    assert payload["rule_code"] == "P7"


def test_an_unpublish_returns_a_draft_and_a_revert_resumes_it(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario(engine: Any) -> Any:
        event_id = await _seed(engine, state=EventState.PUBLISHED)
        await _deliver(
            engine, APPLY, _applied(event_id, "unpublish_event", expected_target_state="published")
        )
        frozen = await _row(engine, event_id)
        await _deliver(engine, REVERT, _reverted(event_id, "unpublish_event"))
        return frozen, await _row(engine, event_id), await _outbox(engine, event_id)

    frozen, row, outbox = _run(integration_session_maker, scenario)

    assert (frozen.state, frozen.unpublished_by_account_status) == ("draft", False)
    assert row.state == "published"
    (unpublished, published) = outbox
    assert unpublished[0] == "events.event.unpublished"
    assert unpublished[1]["previous_state"] == "published"
    assert published[0] == "events.event.published"
    assert (published[1]["via"], published[1]["is_resume"]) == ("restored", True)


def test_hide_and_remove_freeze_the_event_and_a_revert_restores_it_unless_it_started(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario(engine: Any) -> Any:
        hidden_id = await _seed(engine, state=EventState.PUBLISHED)
        removed_id = await _seed(engine, state=EventState.PUBLISHED)
        late_id = await _seed(engine, state=EventState.PUBLISHED)
        await _deliver(engine, APPLY, _applied(hidden_id, "hide_content"))
        await _deliver(engine, APPLY, _applied(removed_id, "remove_content"))
        await _deliver(engine, APPLY, _applied(late_id, "hide_content"))
        hidden, removed = await _row(engine, hidden_id), await _row(engine, removed_id)
        async with AsyncSession(engine) as session:
            await session.execute(
                EventModel.__table__.update()
                .where(EventModel.id == late_id)
                .values(
                    start_at=datetime.now(UTC) - timedelta(hours=1),
                    end_at=datetime.now(UTC) + timedelta(hours=2),
                )
            )
            await session.commit()
        await _deliver(engine, REVERT, _reverted(hidden_id, "hide_content"))
        await _deliver(engine, REVERT, _reverted(removed_id, "remove_content"))
        await _deliver(engine, REVERT, _reverted(late_id, "hide_content"))
        return (
            hidden,
            removed,
            await _row(engine, hidden_id),
            await _row(engine, removed_id),
            await _row(engine, late_id),
            await _outbox(engine, hidden_id),
        )

    hidden, removed, hidden_after, removed_after, late_after, outbox = _run(
        integration_session_maker, scenario
    )

    assert (hidden.state, hidden.removed_at) == ("hidden", None)
    assert (removed.state, removed.removed_at is not None) == ("hidden", True)
    assert (hidden_after.state, removed_after.state, removed_after.removed_at) == (
        "published",
        "published",
        None,
    )
    assert late_after.state == "hidden"
    (hidden_event, _) = outbox
    assert set(hidden_event[1]) == HIDDEN_KEYS
    assert hidden_event[1]["reason_kind"] == "moderator"


def test_a_moderator_cancel_is_final_and_a_revert_never_resumes_a_cancelled_event(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario(engine: Any) -> Any:
        event_id = await _seed(engine, state=EventState.PUBLISHED)
        await _deliver(engine, APPLY, _applied(event_id, "cancel_event"))
        await _deliver(engine, REVERT, _reverted(event_id, "hide_content"))
        return await _row(engine, event_id), await _outbox(engine, event_id)

    row, outbox = _run(integration_session_maker, scenario)

    assert (row.state, row.cancelled_by, row.cancellation_counted, row.cancel_reason_code) == (
        "cancelled",
        "moderator",
        False,
        "moderator_decision",
    )
    assert [name for name, _ in outbox] == ["events.event.cancelled"]


def test_an_approval_after_the_start_never_publishes(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario(engine: Any) -> Any:
        start = datetime.now(UTC) - timedelta(hours=1)
        event_id = await _seed(
            engine,
            state=EventState.UNDER_REVIEW,
            ever_published=False,
            start_at=start,
            end_at=start + timedelta(hours=3),
        )
        await _deliver(
            engine, APPLY, _applied(event_id, "approve_event", expected_target_state="under_review")
        )
        return await _row(engine, event_id), await _outbox(engine, event_id)

    row, outbox = _run(integration_session_maker, scenario)

    assert row.state == "under_review"
    assert [name for name, _ in outbox] == ["events.moderation_action.rejected"]


def test_other_targets_and_actions_are_ignored(integration_session_maker: SessionMaker) -> None:
    async def scenario(engine: Any) -> Any:
        event_id = await _seed(engine, state=EventState.PUBLISHED)
        await _deliver(engine, APPLY, _applied(event_id, "warn"))
        await _deliver(engine, APPLY, _applied(event_id, "hide_content", target_type="message"))
        return await _row(engine, event_id), await _outbox(engine, event_id)

    row, outbox = _run(integration_session_maker, scenario)

    assert (row.state, outbox) == ("published", [])


def _job() -> Any:
    return {job.name: job for job in build_module_jobs()}[JOB]


def test_the_auto_approval_publishes_each_overdue_round_once_and_skips_the_rest(
    integration_session_maker: SessionMaker,
) -> None:
    now = datetime.now(UTC)
    overdue = {
        "review_due_at": now - timedelta(hours=1),
        "review_requested_at": now - timedelta(hours=25),
    }

    async def scenario(engine: Any) -> Any:
        late = await _seed(engine, state=EventState.UNDER_REVIEW, ever_published=False, **overdue)
        resumed = await _seed(engine, state=EventState.UNDER_REVIEW, ever_published=True, **overdue)
        not_due = await _seed(
            engine,
            state=EventState.UNDER_REVIEW,
            ever_published=False,
            review_due_at=now + timedelta(hours=5),
        )
        always = await _seed(
            engine,
            state=EventState.UNDER_REVIEW,
            ever_published=False,
            always_review=True,
            **overdue,
        )
        decided = await _seed(
            engine, state=EventState.UNDER_REVIEW, ever_published=False, **overdue
        )
        await _deliver(
            engine,
            APPLY,
            _applied(
                decided, "approve_event", expected_target_state="under_review", review_round=1
            ),
        )
        for _ in range(2):
            async with AsyncSession(engine) as session:
                await _job().handler(session, {})
                await session.commit()
        states = {
            name: (await _row(engine, event_id)).state
            for name, event_id in (
                ("late", late),
                ("resumed", resumed),
                ("not_due", not_due),
                ("always", always),
                ("decided", decided),
            )
        }
        return (
            states,
            await _outbox(engine, late),
            await _outbox(engine, resumed),
            await _outbox(engine, decided),
        )

    states, late, resumed, decided = _run(integration_session_maker, scenario)

    assert states == {
        "late": "published",
        "resumed": "published",
        "not_due": "under_review",
        "always": "under_review",
        "decided": "published",
    }
    assert [(name, payload["via"], payload["post_review_flagged"]) for name, payload in late] == [
        ("events.event.published", "auto_approved", True)
    ]
    assert [(payload["via"], payload["is_resume"]) for _, payload in resumed] == [
        ("auto_approved", True)
    ]
    assert [payload["via"] for _, payload in decided] == ["review_approved"]


def test_the_target_reader_serves_events_and_photos_by_what_the_viewer_may_open(
    integration_session_maker: SessionMaker,
) -> None:
    media_id, private_media = uuid4(), uuid4()
    member, stranger = uuid4(), uuid4()

    async def scenario(engine: Any) -> Any:
        organizer = uuid4()
        public_id = await _seed(
            engine, organizer_id=organizer, state=EventState.PUBLISHED, audience=EventType.PUBLIC
        )
        private_id = await _seed(
            engine, organizer_id=organizer, state=EventState.PUBLISHED, audience=EventType.PRIVATE
        )
        hidden_id = await _seed(
            engine, organizer_id=organizer, state=EventState.HIDDEN, audience=EventType.PUBLIC
        )
        async with AsyncSession(engine) as session:
            session.add(make_photo(public_id, 0, media_id=media_id))
            session.add(make_photo(private_id, 0, media_id=private_media))
            await session.commit()
        async with AsyncSession(engine) as session:
            reader = EventsModerationTargetReader(
                SqlAlchemyEventLifecycleRepository(session), _Membership({(private_id, member)})
            )
            return {
                "guest_public": await reader.snapshot("event", public_id, None),
                "guest_private": await reader.snapshot("event", private_id, None),
                "stranger_private": await reader.snapshot("event", private_id, stranger),
                "member_private": await reader.snapshot("event", private_id, member),
                "organizer_hidden": await reader.snapshot("event", hidden_id, organizer),
                "stranger_hidden": await reader.snapshot("event", hidden_id, stranger),
                "photo": await reader.snapshot("photo", media_id, stranger),
                "private_photo": await reader.snapshot("photo", private_media, stranger),
                "unknown": await reader.snapshot("event", uuid4(), None),
                "other_type": await reader.snapshot("user", public_id, None),
                "public_id": public_id,
                "organizer": organizer,
            }

    found = _run(integration_session_maker, scenario)

    public = found["guest_public"]
    assert public is not None and public.owner_user_id == found["organizer"]
    assert public.payload["location_address"] and public.title
    assert found["guest_private"] is None and found["stranger_private"] is None
    private = found["member_private"]
    assert private is not None and private.payload["location_address"] is None
    assert found["organizer_hidden"] is not None and found["stranger_hidden"] is None
    photo = found["photo"]
    assert photo is not None and photo.media_ids == (media_id,) and photo.target_id == media_id
    assert found["private_photo"] is None
    assert found["unknown"] is None and found["other_type"] is None


class _Membership:
    def __init__(self, joined: set[tuple[UUID, UUID]]) -> None:
        self._joined = joined

    async def is_joined(self, event_id: UUID, user_id: UUID) -> bool:
        return (event_id, user_id) in self._joined
