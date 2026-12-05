"""Organizer decisions over PostgreSQL (BRQ-05 S2 step 2, A5, R2, R5, R15, AC2): approve takes a
seat or, when full, a priority Waitlist entry that only emits `join_request.approved` and is
promoted first by the job; decline; the lists; the out-of-order promotion and the restricted
approval are logged."""

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.event_facts import EventFacts
from app.common.contracts.people import PersonRefValue
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.core.database import SqlAlchemyUnitOfWork
from app.core.dependencies import build_event_registry
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.participations.application.dto import DecisionOutcome
from app.modules.participations.application.use_cases.approve_join_request import (
    ApproveJoinRequestUseCase,
)
from app.modules.participations.application.use_cases.decline_join_request import (
    DeclineJoinRequestUseCase,
)
from app.modules.participations.application.use_cases.list_join_requests import (
    ListJoinRequestsUseCase,
)
from app.modules.participations.application.use_cases.list_waitlist import ListWaitlistUseCase
from app.modules.participations.application.use_cases.promote_waitlist import (
    PromoteWaitlistUseCase,
)
from app.modules.participations.application.use_cases.promote_waitlist_entry import (
    PromoteWaitlistEntryUseCase,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationModel,
    RestrictionOverrideLogModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyParticipationRepository,
)
from tests.participations.integration.test_join_event_integration import (
    NOW,
    _async_test,
    _event,
    _Events,
    _join,
)
from tests.participations.integration.test_waitlist_integration import (
    _code,
    _going,
    _join_waitlist,
    _leave,
    _seed_counter,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
REQUESTS = BaseListRequest(
    page_number=1, limit=20, sorting_method=SortingMethod.ASC, sort_key="requested_at"
)
WAITLIST = BaseListRequest(
    page_number=1, limit=20, sorting_method=SortingMethod.ASC, sort_key="position"
)


class _People:
    async def get_person_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, PersonRefValue]:
        return {
            user_id: PersonRefValue(
                user_id=user_id,
                display_name="Aru",
                avatar=None,
                is_deleted=False,
                is_commercial=False,
            )
            for user_id in user_ids
        }

    async def search_by_display_name(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[PersonRefValue], int]:
        return [], 0


def _outbox(session: AsyncSession) -> OutboxStore:
    return OutboxStore(session, build_event_registry())


def _approve(session: AsyncSession, event: EventFacts) -> ApproveJoinRequestUseCase:
    return ApproveJoinRequestUseCase(
        SqlAlchemyParticipationRepository(session),
        _Events(event),
        _outbox(session),
        SqlAlchemyUnitOfWork(session),
        clock=lambda: NOW,
    )


def _decline(session: AsyncSession, event: EventFacts) -> DeclineJoinRequestUseCase:
    return DeclineJoinRequestUseCase(
        SqlAlchemyParticipationRepository(session),
        _Events(event),
        _outbox(session),
        SqlAlchemyUnitOfWork(session),
        clock=lambda: NOW,
    )


def _promote_entry(session: AsyncSession, event: EventFacts) -> PromoteWaitlistEntryUseCase:
    return PromoteWaitlistEntryUseCase(
        SqlAlchemyParticipationRepository(session),
        _Events(event),
        _People(),
        _outbox(session),
        SqlAlchemyUnitOfWork(session),
        clock=lambda: NOW,
    )


async def _event_outbox(maker: SessionMaker, event_id: UUID) -> list[str]:
    async with maker() as session:
        rows = await session.execute(select(OutboxEventModel.name, OutboxEventModel.payload))
        return [name for name, payload in rows.tuples() if payload.get("event_id") == str(event_id)]


async def _override_actions(maker: SessionMaker, event_id: UUID) -> list[str]:
    async with maker() as session:
        return list(
            await session.scalars(
                select(RestrictionOverrideLogModel.action).where(
                    RestrictionOverrideLogModel.event_id == event_id
                )
            )
        )


@_async_test
async def test_approve_takes_a_seat_then_a_priority_entry_that_the_job_promotes_first(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    organizer = uuid4()
    event = _event(uuid4(), organizer, capacity=3, policy="approval")  # two participant seats
    await _seed_counter(maker, event)
    first, second, third, declined = uuid4(), uuid4(), uuid4(), uuid4()
    request_ids: dict[UUID, UUID] = {}
    for user_id in (first, second, third, declined):
        async with maker() as session:
            state = await _join(session, event).execute(user_id, event.event_id)
        assert state.participation is not None
        request_ids[user_id] = state.participation.id

    async with maker() as session:
        page = await ListJoinRequestsUseCase(
            SqlAlchemyParticipationRepository(session), _Events(event), _People()
        ).execute(organizer, event.event_id, REQUESTS)
    assert {item.participation_id for item in page.items} == set(request_ids.values())
    assert (
        await _code(
            maker,
            lambda session: ListJoinRequestsUseCase(
                SqlAlchemyParticipationRepository(session), _Events(event), _People()
            ).execute(first, event.event_id, REQUESTS),
        )
        == "NOT_EVENT_ORGANIZER"
    )

    for user_id in (first, second):
        async with maker() as session:
            seated = await _approve(session, event).execute(
                organizer, event.event_id, request_ids[user_id]
            )
        assert seated.outcome is DecisionOutcome.GOING
    names_before = await _event_outbox(maker, event.event_id)
    async with maker() as session:
        waitlisted = await _approve(session, event).execute(
            organizer, event.event_id, request_ids[third]
        )
    assert (waitlisted.outcome, waitlisted.waitlist_position) == (DecisionOutcome.WAITLISTED, 1)
    names = await _event_outbox(maker, event.event_id)
    assert Counter(names) - Counter(names_before) == {"participations.join_request.approved": 1}
    assert names.count("participations.participation.joined") == 2

    async with maker() as session:
        await _decline(session, event).execute(organizer, event.event_id, request_ids[declined])
    for user_id in (third, declined):
        assert (
            await _code(
                maker,
                lambda session, user_id=user_id: _decline(session, event).execute(
                    organizer, event.event_id, request_ids[user_id]
                ),
            )
            == "JOIN_REQUEST_NOT_PENDING"
        )

    async with maker() as session:
        repository = SqlAlchemyParticipationRepository(session)
        requests = await ListJoinRequestsUseCase(repository, _Events(event), _People()).execute(
            organizer, event.event_id, REQUESTS
        )
        waitlist = await ListWaitlistUseCase(repository, _Events(event), _People()).execute(
            organizer, event.event_id, WAITLIST
        )
    assert requests.items == ()
    assert [(item.person.user_id, item.is_priority) for item in waitlist.items] == [(third, True)]

    async with maker() as session:
        await _leave(session, event, NOW).execute(first, event.event_id)
    async with maker() as session:
        await PromoteWaitlistUseCase(
            SqlAlchemyParticipationRepository(session), _outbox(session), clock=lambda: NOW
        ).execute(event.event_id)
        await session.commit()
    going_count, going = await _going(maker, event.event_id)
    assert (going_count, going) == (2, {second, third})
    assert "participations.waitlist.joined" not in await _event_outbox(maker, event.event_id)
    assert await _override_actions(maker, event.event_id) == []


@_async_test
async def test_out_of_order_promotion_and_a_restricted_approval_are_logged(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    organizer = uuid4()
    event = _event(uuid4(), organizer, capacity=2, policy="open")  # one participant seat
    await _seed_counter(maker, event)
    member, head, chosen, restricted = uuid4(), uuid4(), uuid4(), uuid4()
    async with maker() as session:
        await _join(session, event).execute(member, event.event_id)
    entries: dict[UUID, UUID] = {}
    for offset, user_id in enumerate((head, chosen)):  # distinct times: the queue order is fixed
        async with maker() as session:
            state = await _join_waitlist(session, event, NOW + timedelta(seconds=offset)).execute(
                user_id, event.event_id
            )
        assert state.waitlist is not None
        entries[user_id] = state.waitlist.waitlist_entry_id

    def promote(user_id: UUID):
        return lambda session: _promote_entry(session, event).execute(
            organizer, event.event_id, entries[user_id]
        )

    assert await _code(maker, promote(chosen)) == "EVENT_FULL"
    async with maker() as session:
        await _leave(session, event, NOW).execute(member, event.event_id)
    async with maker() as session:
        promoted = await promote(chosen)(session)
    assert promoted.person.user_id == chosen
    assert await _code(maker, promote(chosen)) == "WAITLIST_ENTRY_NOT_FOUND"
    assert await _going(maker, event.event_id) == (1, {chosen})

    request_id = uuid4()
    async with maker() as session:
        session.add(
            ParticipationModel(
                id=request_id,
                event_id=event.event_id,
                user_id=restricted,
                status="pending",
                join_path="approval",
                via_reliability_restriction=True,
                requested_at=NOW,
                created_at=NOW,
            )
        )
        await session.commit()
    async with maker() as session:
        approved = await _approve(session, event).execute(organizer, event.event_id, request_id)
    assert (approved.outcome, approved.waitlist_position) == (DecisionOutcome.WAITLISTED, 1)
    assert sorted(await _override_actions(maker, event.event_id)) == [
        "approved_restricted_request",
        "promoted_out_of_order",
    ]
