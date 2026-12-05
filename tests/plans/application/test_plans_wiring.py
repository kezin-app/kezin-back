"""The plans composition (story 18-1): the doubles of `tests/plans/fakes.py` implement the full
Protocols the later stories consume, and `build_plans_deps` binds the worker factories."""

import inspect
from typing import Any

import pytest

from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.events.outbox import EventOutbox
from app.core import dependencies
from app.core.dependencies import build_event_registry, build_plans_deps
from app.modules.plans.domain.interfaces.repositories import (
    PlanItemRepository,
    PlanReminderRepository,
)
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_item_repository import (
    SqlAlchemyPlanItemRepository,
)
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_reminder_repository import (
    SqlAlchemyPlanReminderRepository,
)
from tests.plans.fakes import (
    FakeAccountReader,
    FakeEventReader,
    FakeMembershipReader,
    InMemoryPlanItemRepository,
    InMemoryPlanReminderRepository,
    RecordingOutbox,
)

DOUBLES: list[tuple[type, type]] = [
    (FakeEventReader, EventReader),
    (FakeMembershipReader, EventMembershipReader),
    (FakeAccountReader, AccountReader),
    (RecordingOutbox, EventOutbox),
    (InMemoryPlanItemRepository, PlanItemRepository),
    (SqlAlchemyPlanItemRepository, PlanItemRepository),
    (InMemoryPlanReminderRepository, PlanReminderRepository),
    (SqlAlchemyPlanReminderRepository, PlanReminderRepository),
]


def _port_methods(port: type) -> dict[str, Any]:
    return {
        name: member for name, member in vars(port).items() if inspect.iscoroutinefunction(member)
    }


@pytest.mark.parametrize(
    ("implementation", "port"), DOUBLES, ids=[double.__name__ for double, _ in DOUBLES]
)
def test_implementation_has_every_port_method_with_its_signature(
    implementation: type, port: type
) -> None:
    methods = _port_methods(port)

    assert methods
    for name, member in methods.items():
        found = getattr(implementation, name)
        assert inspect.iscoroutinefunction(found), name
        assert list(inspect.signature(found).parameters) == list(
            inspect.signature(member).parameters
        ), name


def test_plans_deps_bind_the_item_repository_and_the_worker_readers() -> None:
    deps = build_plans_deps(build_event_registry())

    assert deps.items_for is SqlAlchemyPlanItemRepository
    assert deps.events_for is dependencies.event_reader_for
    assert deps.memberships_for is dependencies.event_membership_reader_for
    assert deps.reminders_for is SqlAlchemyPlanReminderRepository
