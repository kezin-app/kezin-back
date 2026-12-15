"""Lock order of a grouped reply (story 10-19 deferred item): the group's open cases come first,
in one id-ordered statement, so two replies on members of one group cannot deadlock."""

import asyncio
from collections.abc import Sequence
from uuid import UUID, uuid4

import pytest

from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.modules.reports.application.dto import ReplyToCaseCommand
from app.modules.reports.application.use_cases.reply_to_admin_case import ReplyToAdminCaseUseCase
from app.modules.reports.domain.entities import AdminCaseState
from app.modules.reports.domain.enums import CaseOutcome
from app.modules.reports.domain.exceptions import ReportCaseNotFoundError

STAFF = StaffPrincipal(uuid4(), uuid4(), StaffRole.MODERATOR, 1)


class _Cases:
    def __init__(self, group_id: UUID | None) -> None:
        self.group_id = group_id
        self.log: list[str] = []

    async def get_group_id(self, case_id: UUID) -> UUID | None:
        self.log.append("group_id")
        return self.group_id

    async def open_member_case_ids(self, group_id: UUID) -> Sequence[UUID]:
        self.log.append("lock_group")
        return []

    async def lock_case(self, case_id: UUID) -> AdminCaseState | None:
        self.log.append("lock_case")
        return None


class _UnitOfWork:
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


def _reply(cases: _Cases, *, apply_to_group: bool) -> None:
    use_case = ReplyToAdminCaseUseCase(
        cases,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        _UnitOfWork(),
        None,  # type: ignore[arg-type]
    )
    command = ReplyToCaseCommand(
        outcome=CaseOutcome.NO_VIOLATION_FOUND,
        template_id=uuid4(),
        reply_text="text",
        apply_to_group=apply_to_group,
        is_bad_faith=False,
    )
    with pytest.raises(ReportCaseNotFoundError):
        asyncio.run(use_case.execute(STAFF, uuid4(), command))


def test_a_grouped_reply_locks_the_whole_group_before_the_requested_case() -> None:
    cases = _Cases(uuid4())

    _reply(cases, apply_to_group=True)

    assert cases.log == ["group_id", "lock_group", "lock_case"]


def test_a_reply_without_the_group_or_a_group_locks_only_the_case() -> None:
    grouped = _Cases(uuid4())
    single = _Cases(None)

    _reply(grouped, apply_to_group=False)
    _reply(single, apply_to_group=True)

    assert grouped.log == ["group_id", "lock_case"]
    assert single.log == ["group_id", "lock_case"]
