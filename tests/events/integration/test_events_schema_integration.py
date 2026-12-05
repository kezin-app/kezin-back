"""The events tables over PostgreSQL: columns, checks, indexes, keys and the test factory
(`events.md` §2; BRQ-04 4.6, 4.7, R2-R7, A4, A5; BRQ-03 S4.2, AC6, AC9; AD-16)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.events.domain.enums import EventState, EventType
from tests.factories.events import (
    NOW,
    make_change,
    make_event,
    make_photo,
    make_transition,
    seed_event,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
EVENT_TABLES = (
    "events",
    "event_photos",
    "event_changes",
    "event_state_transitions",
    "event_saves",
)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


async def _scalar(session_maker: SessionMaker, statement: str, **parameters: Any) -> Any:
    async with session_maker() as session:
        return (await session.execute(text(statement), parameters)).scalar_one()


async def _rows(session_maker: SessionMaker, statement: str, **parameters: Any) -> list[Any]:
    async with session_maker() as session:
        return list((await session.execute(text(statement), parameters)).all())


async def _refused(session_maker: SessionMaker, model: Any, constraint: str) -> None:
    async with session_maker() as session:
        session.add(model)
        with pytest.raises(IntegrityError) as raised:
            await session.flush()
        await session.rollback()
    assert constraint in str(raised.value)


@_async_test
async def test_the_five_tables_exist_with_their_indexes(
    integration_session_maker: SessionMaker,
) -> None:
    indexes = {
        row[0]
        for row in await _rows(
            integration_session_maker,
            "SELECT indexname FROM pg_indexes WHERE tablename = 'events'",
        )
    }

    assert indexes == {
        "pk_events",
        "uq_events_organizer_id",
        "ix_events_feed_city_start",
        "ix_events_feed_category_start",
        "ix_events_location_point",
        "ix_events_search_text_trgm",
        "ix_events_languages",
        "ix_events_review_due",
        "ix_events_completion",
        "ix_events_start_emission",
        "ix_events_organizer_state",
        "ix_events_place_start",
    }
    tables = {
        row[0]
        for row in await _rows(
            integration_session_maker,
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_name LIKE 'event%' AND table_schema = 'public'",
        )
    }
    assert set(EVENT_TABLES) <= tables


@_async_test
async def test_index_definitions_follow_the_contract(
    integration_session_maker: SessionMaker,
) -> None:
    definitions = {
        row[0]: row[1]
        for row in await _rows(
            integration_session_maker,
            "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'events'",
        )
    }

    assert "gin_trgm_ops" in definitions["ix_events_search_text_trgm"]
    assert "USING gist (location_point)" in definitions["ix_events_location_point"]
    feed = definitions["ix_events_feed_city_start"]
    assert "(city_id, start_at)" in feed
    assert "state)::text = 'published'" in feed and "deleted_at IS NULL" in feed
    assert "review_due_at" in definitions["ix_events_review_due"]
    assert "started_emitted_at IS NULL" in definitions["ix_events_start_emission"]


@_async_test
async def test_only_the_same_module_has_foreign_keys(
    integration_session_maker: SessionMaker,
) -> None:
    rows = await _rows(
        integration_session_maker,
        "SELECT conrelid::regclass::text, confrelid::regclass::text FROM pg_constraint "
        "WHERE contype = 'f' AND (conrelid::regclass::text LIKE 'event%' "
        "OR confrelid::regclass::text LIKE 'event%')",
    )

    assert {(table, referred) for table, referred in rows} == {
        ("event_photos", "events"),
        ("event_changes", "events"),
        ("event_state_transitions", "events"),
        ("event_saves", "events"),
    }


@_async_test
async def test_no_check_constraint_is_left_not_validated(
    integration_session_maker: SessionMaker,
) -> None:
    unvalidated = await _rows(
        integration_session_maker,
        "SELECT conname FROM pg_constraint WHERE NOT convalidated "
        "AND conrelid::regclass::text LIKE 'event%'",
    )

    assert unvalidated == []


@pytest.mark.parametrize("audience", list(EventType))
@pytest.mark.parametrize("state", list(EventState))
@_async_test
async def test_the_factory_seeds_an_event_in_every_state_and_audience(
    integration_session_maker: SessionMaker, state: EventState, audience: EventType
) -> None:
    async with integration_session_maker() as session:
        event = await seed_event(session, state=state, audience=audience, photos=2)
        await session.commit()

    row = (
        await _rows(
            integration_session_maker,
            "SELECT state, type, search_text, first_published_at FROM events WHERE id = :id",
            id=event.id,
        )
    )[0]
    assert (row.state, row.type) == (state.value, audience.value)
    assert (
        row.search_text
        == "evening board games bring a favourite board game and meet new people in the city."
    )
    assert (row.first_published_at is not None) == (
        state
        in (EventState.PUBLISHED, EventState.HIDDEN, EventState.COMPLETED, EventState.CANCELLED)
    )
    assert await _scalar(integration_session_maker, "SELECT count(*) FROM event_photos") == 2


@_async_test
async def test_a_returned_draft_can_be_a_never_published_or_an_ever_published_event(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        never = await seed_event(session, state="draft")
        ever = await seed_event(session, state="draft", ever_published=True)
        await session.commit()

    assert never.first_published_at is None
    assert ever.first_published_at is not None


@_async_test
async def test_a_client_draft_id_is_unique_per_organizer(
    integration_session_maker: SessionMaker,
) -> None:
    organizer, draft = uuid4(), uuid4()
    async with integration_session_maker() as session:
        session.add(make_event(organizer_id=organizer, client_draft_id=draft))
        await session.commit()
        session.add(make_event(organizer_id=uuid4(), client_draft_id=draft))
        await session.commit()

    await _refused(
        integration_session_maker,
        make_event(organizer_id=organizer, client_draft_id=draft),
        "uq_events_organizer_id",
    )


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"type": "secret"}, "ck_events_type"),
        ({"state": "deleted"}, "ck_events_state"),
        ({"title": "Four"}, "ck_events_title"),
        ({"description": "Too short."}, "ck_events_description"),
        ({"languages": []}, "ck_events_languages"),
        ({"languages": ["de"]}, "ck_events_languages"),
        ({"end_at": NOW + timedelta(days=3)}, "ck_events_end_after_start"),
        ({"meeting_point_address": "Gate 3"}, "ck_events_meeting_point"),
        ({"meeting_point_note": "Blue sign"}, "ck_events_meeting_point"),
        ({"capacity": 1}, "ck_events_capacity"),
        ({"join_policy": "invite"}, "ck_events_join_policy"),
        ({"capacity": 2, "join_policy": "open"}, "ck_events_public_pair_needs_approval"),
        (
            {"restriction_age_min": 17, "restriction_justification": "age_appropriate_activity"},
            "ck_events_restriction_age_min",
        ),
        (
            {
                "restriction_age_min": 30,
                "restriction_age_max": 20,
                "restriction_justification": "age_appropriate_activity",
            },
            "ck_events_restriction_age_max",
        ),
        (
            {
                "restriction_gender": "other",
                "restriction_justification": "age_appropriate_activity",
            },
            "ck_events_restriction_gender",
        ),
        ({"restriction_gender": "female"}, "ck_events_restriction_justification"),
        ({"restriction_age_min": 20}, "ck_events_restriction_justification"),
        ({"restriction_justification": "because"}, "ck_events_restriction_justification_value"),
        ({"skill_level": "expert"}, "ck_events_skill_level"),
        ({"cost_amount_kzt": -1, "cost_covers": "Tickets"}, "ck_events_cost_amount_kzt"),
        ({"cost_amount_kzt": 500}, "ck_events_cost_details"),
        ({"cost_covers": "Tickets"}, "ck_events_cost_details"),
        ({"review_reasons": ["bored"]}, "ck_events_review_reasons"),
        ({"state": "cancelled", "cancel_reason_code": None}, "ck_events_cancelled_reason"),
        ({"cancel_reason_code": "whim"}, "ck_events_cancel_reason_code"),
        ({"cancel_reason_code": "other"}, "ck_events_cancel_reason_text"),
        ({"cancelled_by": "stranger"}, "ck_events_cancelled_by"),
        (
            {"state": "draft", "first_published_at": NOW, "deleted_at": NOW},
            "ck_events_deleted_never_published",
        ),
    ],
)
@_async_test
async def test_the_database_refuses_an_event_that_breaks_a_check(
    integration_session_maker: SessionMaker, overrides: dict[str, Any], constraint: str
) -> None:
    event = make_event()
    for column, value in overrides.items():
        setattr(event, column, value)

    await _refused(integration_session_maker, event, constraint)


@_async_test
async def test_a_complete_event_with_every_optional_group_is_accepted(
    integration_session_maker: SessionMaker,
) -> None:
    from tests.factories.events import point

    async with integration_session_maker() as session:
        event = make_event(
            languages=["ru", "kk"],
            meeting_point_address="Gate 3",
            meeting_point_point=point("POINT(76.95 43.25)"),
            meeting_point_note="Blue sign",
            restriction_age_min=25,
            restriction_age_max=35,
            restriction_gender="female",
            restriction_justification="comfort_and_trust_in_group",
            skill_level="beginner",
            cost_amount_kzt=0,
            cost_covers="Tickets",
            district_id=uuid4(),
            location_place_id=uuid4(),
        )
        session.add(event)
        await session.commit()

    assert await _scalar(integration_session_maker, "SELECT count(*) FROM events") == 1


@_async_test
async def test_search_text_is_generated_lowercase_and_matches_with_ilike(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        await seed_event(
            session,
            title="Шахматы в парке",
            description="Приходите играть в ШАХМАТЫ на свежем воздухе.",
        )
        await seed_event(session)
        await session.commit()

    found = await _rows(
        integration_session_maker,
        "SELECT title FROM events WHERE search_text ILIKE :pattern",
        pattern="%шахматы%",
    )

    assert [row.title for row in found] == ["Шахматы в парке"]


@_async_test
async def test_photos_are_unique_by_position_limited_to_five_with_optional_alt_text(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        event = await seed_event(session, photos=1)
        await session.commit()

    await _refused(integration_session_maker, make_photo(event.id, 0), "uq_event_photos_event_id")
    await _refused(integration_session_maker, make_photo(event.id, 5), "ck_event_photos_position")
    async with integration_session_maker() as session:
        session.add(make_photo(event.id, 1, alt_text=""))
        await session.commit()


@_async_test
async def test_deleting_an_event_cascades_to_photos_and_saves_only(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        event = await seed_event(session, state="draft", photos=2, saved_by=[uuid4()])
        await session.commit()

    async with integration_session_maker() as session:
        with pytest.raises(IntegrityError):
            await session.execute(text("DELETE FROM events"))
        await session.rollback()
        await session.execute(text("DELETE FROM event_state_transitions"))
        await session.execute(text("DELETE FROM events WHERE id = :id"), {"id": event.id})
        await session.commit()

    assert await _scalar(integration_session_maker, "SELECT count(*) FROM event_photos") == 0
    assert await _scalar(integration_session_maker, "SELECT count(*) FROM event_saves") == 0


@_async_test
async def test_a_save_is_unique_per_user_and_event(
    integration_session_maker: SessionMaker,
) -> None:
    user = uuid4()
    async with integration_session_maker() as session:
        event = await seed_event(session, saved_by=[user])
        await session.commit()

    async with integration_session_maker() as session:
        await session.execute(
            text("INSERT INTO event_saves (user_id, event_id) VALUES (:user, :event)"),
            {"user": uuid4(), "event": event.id},
        )
        with pytest.raises(IntegrityError) as raised:
            await session.execute(
                text("INSERT INTO event_saves (user_id, event_id) VALUES (:user, :event)"),
                {"user": user, "event": event.id},
            )
        await session.rollback()
    assert "pk_event_saves" in str(raised.value)


@_async_test
async def test_changes_and_transitions_store_their_contract_columns(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        event = await seed_event(session)
        session.add(make_change(event.id, confirmed_count_at_change=4))
        session.add(
            make_transition(event.id, EventState.DRAFT, from_state="published", reason="Returned")
        )
        await session.commit()

    change = (
        await _rows(
            integration_session_maker,
            "SELECT left_after_change_count, counted_as_cancellation, old_values FROM event_changes",
        )
    )[0]
    assert (change.left_after_change_count, change.counted_as_cancellation) == (0, False)
    assert "start_at" in change.old_values
    await _refused(
        integration_session_maker,
        make_transition(event.id, EventState.DRAFT, actor_kind="bot"),
        "ck_event_state_transitions_actor_kind",
    )
    await _refused(
        integration_session_maker,
        make_transition(event.id, EventState.DRAFT, from_state="gone"),
        "ck_event_state_transitions_from_state",
    )
