"""The reports schema over PostgreSQL: checks, partial unique indexes and the case-number
allocator (`reports.md` §2; BRQ-11 4.7, A3, AC4, R2)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.reports.infrastructure.persistence.sqlalchemy_case_number_repository import (
    SqlAlchemyCaseNumberRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ModerationActionModel,
    ReportCaseModel,
)

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


_counter = 0


def _case(**columns: Any) -> ReportCaseModel:
    global _counter
    _counter += 1
    values: dict[str, Any] = {
        "id": uuid4(),
        "case_number": f"KZ-2026-{_counter:06d}",
        "kind": "report",
        "source": "app",
        "reporter_user_id": uuid4(),
        "target_type": "event",
        "target_id": uuid4(),
        "category": "r1",
        "description": "x" * 20,
        "due_at": NOW + timedelta(days=20),
    }
    values.update(columns)
    return ReportCaseModel(**values)


def _action(**columns: Any) -> ModerationActionModel:
    values: dict[str, Any] = {
        "id": uuid4(),
        "actor_kind": "system",
        "action_type": "hide_content",
        "target_type": "message",
        "target_id": uuid4(),
        "rule_code": "P3",
        "reason": "facts",
        "starts_at": NOW,
    }
    values.update(columns)
    return ModerationActionModel(**values)


async def _insert(session_maker: SessionMaker, *rows: Any) -> None:
    async with session_maker() as session:
        session.add_all(rows)
        await session.commit()


async def _refused(session_maker: SessionMaker, *rows: Any) -> str:
    async with session_maker() as session:
        session.add_all(rows)
        with pytest.raises(IntegrityError) as raised:
            await session.commit()
        await session.rollback()
    return str(raised.value)


@_async_test
async def test_a_case_with_defaults_is_stored(integration_session_maker: SessionMaker) -> None:
    case = _case()
    await _insert(integration_session_maker, case)

    async with integration_session_maker() as session:
        row = (
            await session.execute(
                text("SELECT status, happened_offline, is_bad_faith FROM report_case")
            )
        ).one()

    assert tuple(row) == ("received", False, False)


@_async_test
async def test_the_same_open_report_twice_is_refused_and_a_closed_one_is_not(
    integration_session_maker: SessionMaker,
) -> None:
    reporter, target = uuid4(), uuid4()
    first = _case(reporter_user_id=reporter, target_id=target)
    await _insert(integration_session_maker, first)

    message = await _refused(
        integration_session_maker, _case(reporter_user_id=reporter, target_id=target)
    )
    assert "uq_report_case_open_duplicate" in message

    async with integration_session_maker() as session:
        await session.execute(
            text("UPDATE report_case SET status = 'closed' WHERE id = :id"), {"id": first.id}
        )
        await session.commit()
    await _insert(integration_session_maker, _case(reporter_user_id=reporter, target_id=target))


@_async_test
async def test_a_message_reported_twice_is_one_case_whatever_the_category(
    integration_session_maker: SessionMaker,
) -> None:
    reporter, message_id = uuid4(), uuid4()
    await _insert(
        integration_session_maker,
        _case(reporter_user_id=reporter, target_type="message", target_id=message_id),
    )

    message = await _refused(
        integration_session_maker,
        _case(
            reporter_user_id=reporter,
            target_type="message",
            target_id=message_id,
            category="r3",
        ),
    )

    assert "uq_report_case_open_message_duplicate" in message


@_async_test
async def test_one_appeal_per_subject_and_one_event_review_per_round(
    integration_session_maker: SessionMaker,
) -> None:
    original = _case()
    await _insert(integration_session_maker, original)
    appeal = {"kind": "appeal", "appeal_subject_type": "case_reply"}
    await _insert(integration_session_maker, _case(appeal_of_case_id=original.id, **appeal))
    assert "uq_report_case_appeal_case" in await _refused(
        integration_session_maker, _case(appeal_of_case_id=original.id, **appeal)
    )

    event_id = uuid4()
    review: dict[str, Any] = {
        "kind": "event_review",
        "source": "system",
        "reporter_user_id": None,
        "target_id": event_id,
        "review_round": 1,
        "category": None,
    }
    await _insert(integration_session_maker, _case(**review))
    assert "uq_report_case_event_review_round" in await _refused(
        integration_session_maker, _case(**review)
    )
    await _insert(integration_session_maker, _case(**{**review, "review_round": 2}))


@pytest.mark.parametrize(
    ("columns", "constraint"),
    [
        ({"kind": "other"}, "ck_report_case_kind"),
        ({"category": "r18"}, "ck_report_case_category"),
        ({"category": None}, "ck_report_case_category_required"),
        ({"category": "r10"}, "ck_report_case_category_system"),
        ({"severity": "s5"}, "ck_report_case_severity"),
        ({"status": "open"}, "ck_report_case_status"),
        ({"status": "answered"}, "ck_report_case_answered_reply"),
        ({"description": "too short"}, "ck_report_case_description"),
        ({"happened_offline": True}, "ck_report_case_offline_date"),
        ({"target_type": "platform"}, "ck_report_case_target_id"),
        ({"is_depicted_person": True}, "ck_report_case_depicted_person"),
        ({"case_number": "KZ-26-1"}, "ck_report_case_case_number"),
        ({"reporter_user_id": None}, "ck_report_case_reporter_exclusive"),
        ({"reporter_email": "a@example.com"}, "ck_report_case_reporter_email_kind"),
        ({"kind": "appeal"}, "ck_report_case_appeal_subject"),
    ],
)
def test_a_bad_case_value_is_refused_naming_the_constraint(
    integration_session_maker: SessionMaker, columns: dict[str, Any], constraint: str
) -> None:
    message = asyncio.run(_refused(integration_session_maker, _case(**columns)))

    assert constraint in message


@_async_test
async def test_a_guest_complaint_has_an_email_and_no_user(
    integration_session_maker: SessionMaker,
) -> None:
    await _insert(
        integration_session_maker,
        _case(
            kind="guest_complaint",
            source="web_form",
            reporter_user_id=None,
            reporter_email="guest@example.com",
        ),
    )


@pytest.mark.parametrize(
    ("columns", "constraint"),
    [
        ({"action_type": "ban", "rule_code": None}, "ck_moderation_action_rule_code_set"),
        ({"reason": None}, "ck_moderation_action_reason_set"),
        ({"rule_code": "P20"}, "ck_moderation_action_rule_code"),
        ({"action_type": "restrict"}, "ck_moderation_action_restrict_kind"),
        ({"actor_kind": "staff"}, "ck_moderation_action_actor_staff"),
        ({"target_type": "platform"}, "ck_moderation_action_target_type"),
    ],
)
def test_a_bad_moderation_action_is_refused_naming_the_constraint(
    integration_session_maker: SessionMaker, columns: dict[str, Any], constraint: str
) -> None:
    message = asyncio.run(_refused(integration_session_maker, _action(**columns)))

    assert constraint in message


@_async_test
async def test_restore_and_approve_need_no_rule_or_reason(
    integration_session_maker: SessionMaker,
) -> None:
    await _insert(
        integration_session_maker,
        _action(action_type="restore", rule_code=None, reason=None),
        _action(action_type="approve_event", target_type="event", rule_code=None, reason=None),
    )


@_async_test
async def test_the_allocator_counts_from_one_per_almaty_year(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        repository = SqlAlchemyCaseNumberRepository(session)
        first = await repository.allocate(NOW)
        second = await repository.allocate(NOW)
        new_year = await repository.allocate(datetime(2026, 12, 31, 20, 0, tzinfo=UTC))
        await session.commit()

    assert (first, second, new_year) == ("KZ-2026-000001", "KZ-2026-000002", "KZ-2027-000001")


@_async_test
async def test_the_allocator_refuses_a_counter_past_999999(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        await session.execute(text("INSERT INTO report_case_counter VALUES (2026, 999999)"))
        await session.commit()

    async with integration_session_maker() as session:
        with pytest.raises(IntegrityError) as raised:
            await SqlAlchemyCaseNumberRepository(session).allocate(NOW)
        await session.rollback()

    assert "ck_report_case_counter_last_value" in str(raised.value)


@_async_test
async def test_concurrent_allocations_give_distinct_numbers(
    integration_session_maker: SessionMaker,
) -> None:
    async def allocate() -> str:
        async with integration_session_maker() as session:
            number = await SqlAlchemyCaseNumberRepository(session).allocate(NOW)
            await session.commit()
            return number

    numbers = await asyncio.gather(*(allocate() for _ in range(5)))

    assert sorted(numbers) == [f"KZ-2026-{n:06d}" for n in range(1, 6)]
