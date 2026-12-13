"""The reader ports, the export provider and the merge subscriber of reports against the database
(reports story 10-13; BRQ-02 A8, S6, R8; BRQ-13 A11, A6; BRQ-11 R9; BRQ-04 R1)."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import dependencies
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.modules.reports.application.operations.create_moderation_action_operation import (
    CreateActionCommand,
)
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    RestrictionKind,
    Severity,
    TargetType,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ReportCaseModel,
    ReportCasePoliceReportModel,
)
from app.modules.reports.public.personal_data_export_reader import ReportsPersonalDataExportReader
from tests.integration_helpers import run_db_operation
from tests.outbox_harness import OutboxHarness
from tests.reports.integration.reports_support import (
    create_action,
    seed_case,
    seed_user,
    shift_action,
)

pytestmark = pytest.mark.integration


def _restrict(subject: UUID, case_id: UUID) -> UUID:
    return create_action(
        CreateActionCommand(
            action_type=ActionType.RESTRICT,
            actor_kind=ActorKind.STAFF,
            actor_staff_id=uuid4(),
            target_type=TargetType.USER,
            target_id=subject,
            subject_user_id=subject,
            case_id=case_id,
            restriction_kind=RestrictionKind.NO_PUBLIC_EVENT_CREATION,
            duration_days=7,
            rule_code="P15",
            reason="Repeated spam in public events.",
            severity=Severity.S3,
        )
    )


def _restriction(user_id: UUID, kind: str = "no_public_event_creation") -> Any:
    async def read(session: AsyncSession) -> Any:
        return await dependencies.get_moderation_restriction_reader(session).get_active_restriction(
            user_id, kind
        )

    return run_db_operation(read)


def test_an_active_no_public_event_creation_restriction_is_read_until_it_ends_or_is_reverted() -> (
    None
):
    organizer = seed_user()
    reporter = seed_user()
    case_id = seed_case(reporter_user_id=reporter, target_owner_user_id=organizer)
    action_id = _restrict(organizer, case_id)

    active = _restriction(organizer)
    assert (active.action_id, active.case_id, active.kind) == (
        action_id,
        case_id,
        "no_public_event_creation",
    )
    assert active.ends_at is not None
    assert _restriction(organizer, "approval_only_joining") is None
    assert _restriction(reporter) is None

    past = datetime.now(UTC) - timedelta(minutes=1)
    shift_action(action_id, starts_at=past - timedelta(days=7), ends_at=past)
    assert _restriction(organizer) is None


def test_open_matters_hold_the_target_and_the_media_of_open_cases_and_retained_police_cases() -> (
    None
):
    reporter = seed_user()
    target_owner = seed_user()
    invitation = uuid4()
    open_case = seed_case(
        reporter_user_id=reporter,
        target_owner_user_id=target_owner,
        target_type="invitation",
        target_id=invitation,
        category="r11",
    )
    closed = seed_case(
        reporter_user_id=reporter,
        category="r7",
        status="closed",
        closed_at=datetime.now(UTC),
        close_reason="appeal_window_elapsed",
        retention_until=datetime.now(UTC) + timedelta(days=300),
    )
    police = seed_case(
        reporter_user_id=reporter,
        target_type="invitation",
        target_id=uuid4(),
        category="r11",
        status="closed",
        closed_at=datetime.now(UTC),
        close_reason="appeal_window_elapsed",
        retention_until=datetime.now(UTC) + timedelta(days=300),
    )

    async def add_police_report(session: AsyncSession) -> None:
        session.add(
            ReportCasePoliceReportModel(
                id=uuid4(),
                case_id=police,
                police_report_ref="KUI-1",
                reported_at=datetime.now(UTC),
                recorded_by=uuid4(),
            )
        )
        await session.commit()

    run_db_operation(add_police_report)

    async def read(user_id: UUID) -> Any:
        reader = dependencies.get_worker_open_matters_reader()
        return await reader.get_open_matters(user_id)

    matters = asyncio.run(read(reporter))
    by_case = {matter.case_id: matter for matter in matters}
    assert closed not in by_case
    assert set(by_case) == {open_case, police}
    invitation_matter = by_case[open_case]
    assert (invitation_matter.module, invitation_matter.object_type) == (
        "invitations",
        "invitation",
    )
    assert invitation_matter.object_ids == (invitation,)
    owner_matters = asyncio.run(read(target_owner))
    assert [m.case_id for m in owner_matters] == [open_case]


def test_an_open_case_about_a_user_links_its_parties_and_holds_nothing() -> None:
    reporter = seed_user()
    owner = seed_user()
    about_user = seed_case(reporter_user_id=reporter, target_owner_user_id=owner)
    closed = seed_case(
        reporter_user_id=reporter,
        target_owner_user_id=owner,
        category="r7",
        status="closed",
        closed_at=datetime.now(UTC),
        close_reason="appeal_window_elapsed",
        retention_until=datetime.now(UTC) + timedelta(days=300),
    )

    async def linked(user_id: UUID, case_id: UUID) -> bool:
        reader = dependencies.get_worker_open_matters_reader()
        return await reader.is_linked_case(user_id, case_id)

    async def matters(user_id: UUID) -> Any:
        return await dependencies.get_worker_open_matters_reader().get_open_matters(user_id)

    assert asyncio.run(linked(reporter, about_user))
    assert asyncio.run(linked(owner, about_user))
    assert not asyncio.run(linked(seed_user(), about_user))
    assert not asyncio.run(linked(owner, closed))
    assert asyncio.run(matters(owner)) == ()


def test_the_export_lists_the_users_own_cases_and_decisions_only() -> None:
    user = seed_user()
    other = seed_user()
    mine = seed_case(reporter_user_id=user, target_owner_user_id=other)
    seed_case(reporter_user_id=other, target_owner_user_id=user)
    _restrict(user, mine)

    (provider,) = [
        item
        for item in dependencies.get_export_providers()
        if isinstance(item, ReportsPersonalDataExportReader)
    ]
    section = asyncio.run(provider.export_user_data(user))

    cases = section["cases"]
    assert isinstance(cases, list) and len(cases) == 1
    assert cases[0]["case_number"].startswith("KZ-")
    decisions = section["decisions"]
    assert isinstance(decisions, list) and decisions[0]["rule_code"] == "P15"
    assert "reporter" not in str(section) and str(other) not in str(section)


def test_the_merge_moves_the_provisional_accounts_cases_to_the_target(
    integration_settings: Any,
) -> None:
    provisional = seed_user()
    target = seed_user()
    case_id = seed_case(reporter_user_id=provisional)

    async def scenario() -> None:
        async with OutboxHarness(
            integration_settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            await harness.emit(
                provisional,
                name="users.user.merged",
                version=1,
                payload={
                    "user_id": provisional,
                    "merged_into_user_id": target,
                    "merged_at": datetime.now(UTC),
                },
            )
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())

    async def read(session: AsyncSession) -> ReportCaseModel:
        return (
            await session.execute(select(ReportCaseModel).where(ReportCaseModel.id == case_id))
        ).scalar_one()

    assert run_db_operation(read).reporter_user_id == target
