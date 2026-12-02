import asyncio
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.media import MediaImageValue, MediaNotFound
from app.common.contracts.moderation_targets import ModerationTargetSnapshot
from app.common.events.envelope import DomainEvent, EventEnvelope
from app.common.idempotency.entities import StoredResponse
from app.modules.reports.application.dto import CreateReportCommand
from app.modules.reports.application.use_cases.create_report import CreateReportUseCase
from app.modules.reports.domain.entities import CaseRecord, NewCase, NewCaseSnapshot
from app.modules.reports.domain.enums import (
    CaseKind,
    CaseStatus,
    Category,
    Severity,
    TargetType,
)
from app.modules.reports.domain.exceptions import (
    CannotReportOwnContentError,
    ReportCategoryNotAllowedError,
    ReportEvidenceInvalidError,
    ReportTargetNotFoundError,
)
from app.modules.reports.domain.interfaces.repositories import OpenCaseConflictError
from tests.reports.application.fakes import FakeActions


class _AnyCaseActions(FakeActions):
    async def case_exists(self, case_id: UUID) -> bool:
        return True


NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
REPORTER = uuid4()
OWNER = uuid4()
TARGET = uuid4()


def _record(case: NewCase) -> CaseRecord:
    return CaseRecord(
        id=case.id,
        case_number=case.case_number,
        kind=case.kind,
        status=case.status,
        created_at=case.created_at,
        due_at=case.due_at,
        review_due_at=case.review_due_at,
    )


@dataclass
class FakeCases:
    existing: CaseRecord | None = None
    conflict: bool = False
    added: list[tuple[NewCase, NewCaseSnapshot | None, tuple[UUID, ...]]] = field(
        default_factory=list
    )
    grouped: list[tuple[UUID, TargetType, UUID]] = field(default_factory=list)
    lookups: int = 0

    async def find_open_report(
        self,
        reporter_user_id: UUID,
        target_type: TargetType,
        target_id: UUID | None,
        category: Category,
    ) -> CaseRecord | None:
        self.lookups += 1
        return self.existing

    async def add_case(
        self, case: NewCase, snapshot: NewCaseSnapshot | None, evidence_media_ids: Sequence[UUID]
    ) -> CaseRecord:
        if self.conflict:
            self.existing = _record(case)
            raise OpenCaseConflictError
        self.added.append((case, snapshot, tuple(evidence_media_ids)))
        return _record(case)

    async def group_on_target(
        self, case_id: UUID, target_type: TargetType, target_id: UUID, owner_user_id: UUID | None
    ) -> None:
        self.grouped.append((case_id, target_type, target_id))


class FakeNumbers:
    async def allocate(self, created_at: datetime) -> str:
        return "KZ-2026-000042"


class FakeReader:
    supported_types = frozenset({"user", "event"})

    def __init__(self, snapshot: ModerationTargetSnapshot | None) -> None:
        self.snapshot_result = snapshot
        self.calls: list[tuple[str, UUID, UUID | None]] = []

    async def snapshot(
        self, target_type: str, target_id: UUID, viewer_id: UUID | None
    ) -> ModerationTargetSnapshot | None:
        self.calls.append((target_type, target_id, viewer_id))
        return self.snapshot_result


class FakeMedia:
    def __init__(self, *, reject: bool = False) -> None:
        self.reject = reject
        self.attached: list[tuple[UUID, tuple[UUID, ...], str, str, UUID | None]] = []
        self.released: list[tuple[UUID, ...]] = []

    async def attach(
        self,
        session: Any,
        owner_id: UUID,
        media_ids: Sequence[UUID],
        purpose: str,
        owner_module: str,
        ref_id: UUID | None = None,
    ) -> Mapping[UUID, MediaImageValue]:
        if self.reject:
            raise MediaNotFound
        self.attached.append((owner_id, tuple(media_ids), purpose, owner_module, ref_id))
        return {}

    async def release(
        self, session: Any, media_ids: Sequence[UUID], owner_module: str, ref_id: UUID | None = None
    ) -> None:
        self.released.append(tuple(media_ids))

    async def retain(
        self, session: Any, media_ids: Collection[UUID], until: datetime, reason: str
    ) -> None:
        return None


class FakeOutbox:
    def __init__(self) -> None:
        self.events: list[DomainEvent] = []

    async def emit(self, event: DomainEvent) -> EventEnvelope:
        self.events.append(event)
        return None  # type: ignore[return-value]


class FakeCompletion:
    def __init__(self) -> None:
        self.recorded: list[tuple[int, Any]] = []

    async def record(self, status_code: int, body: Any = None) -> StoredResponse:
        self.recorded.append((status_code, body))
        return StoredResponse(status_code=status_code, body=body)


class FakeUow:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


def _snapshot(owner: UUID | None = OWNER, target_type: str = "user") -> ModerationTargetSnapshot:
    return ModerationTargetSnapshot(
        target_type=target_type,
        target_id=TARGET,
        owner_user_id=owner,
        title="Aigerim",
        payload={"display_name": "Aigerim"},
        media_ids=(),
        is_removed=False,
    )


def _command(**overrides: Any) -> CreateReportCommand:
    fields: dict[str, Any] = {
        "target_type": TargetType.USER,
        "target_id": TARGET,
        "category": Category.R6,
        "description": "d" * 25,
        "evidence_media_ids": (),
        "happened_offline": False,
        "offline_date": None,
        "contact_allowed": True,
        "is_depicted_person": False,
    }
    fields.update(overrides)
    return CreateReportCommand(**fields)


@dataclass
class World:
    cases: FakeCases
    reader: FakeReader
    media: FakeMedia
    outbox: FakeOutbox
    completion: FakeCompletion
    uow: FakeUow
    use_case: CreateReportUseCase
    actions: FakeActions | None = None


def _world(
    snapshot: ModerationTargetSnapshot | None = None,
    *,
    cases: FakeCases | None = None,
    media: FakeMedia | None = None,
) -> World:
    cases = cases or FakeCases()
    reader = FakeReader(snapshot if snapshot is not None else _snapshot())
    media = media or FakeMedia()
    outbox, uow = FakeOutbox(), FakeUow()
    actions = _AnyCaseActions()
    use_case = CreateReportUseCase(
        cases,  # type: ignore[arg-type]
        FakeNumbers(),
        actions,  # type: ignore[arg-type]
        {"user": reader, "event": reader, "avatar": reader},  # type: ignore[dict-item]
        media,  # type: ignore[arg-type]
        outbox,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        uow,
        clock=lambda: NOW,
    )
    return World(cases, reader, media, outbox, FakeCompletion(), uow, use_case, actions)


def _execute(world: World, command: CreateReportCommand) -> StoredResponse:
    return asyncio.run(world.use_case.execute(REPORTER, command, world.completion))


def test_a_new_report_gets_a_number_a_deadline_and_the_created_event() -> None:
    world = _world()

    stored = _execute(world, _command())

    assert stored.status_code == 201
    case, snapshot, _ = world.cases.added[0]
    assert (case.case_number, case.severity, case.status) == (
        "KZ-2026-000042",
        Severity.S2,
        CaseStatus.RECEIVED,
    )
    assert case.due_at == NOW + timedelta(days=20)
    assert case.triage_due_at == NOW + timedelta(hours=24)
    assert case.target_due_at == NOW + timedelta(days=5)
    assert (case.reporter_user_id, case.target_owner_user_id) == (REPORTER, OWNER)
    assert snapshot is not None and snapshot.title == "Aigerim" and case.snapshot_id == snapshot.id
    assert world.reader.calls == [("user", TARGET, REPORTER)]
    assert world.cases.grouped == [(case.id, TargetType.USER, TARGET)]
    assert [e.name for e in world.outbox.events] == ["reports.case.created"]
    assert stored.body["is_existing"] is False and stored.body["status"] == "received"
    assert world.uow.commits == 1 and world.completion.recorded[0][0] == 201


def test_a_duplicate_returns_the_open_case_with_200_and_changes_nothing() -> None:
    first = _world()
    _execute(first, _command())
    existing = _record(first.cases.added[0][0])
    world = _world(cases=FakeCases(existing=existing))

    stored = _execute(world, _command(evidence_media_ids=(uuid4(),)))

    assert stored.status_code == 200
    assert stored.body["case_id"] == str(existing.id) and stored.body["is_existing"] is True
    assert world.cases.added == [] and world.outbox.events == [] and world.media.attached == []


def test_losing_the_insert_race_returns_the_winner_and_releases_the_evidence() -> None:
    evidence = (uuid4(),)
    world = _world(cases=FakeCases(conflict=True))

    stored = _execute(world, _command(evidence_media_ids=evidence))

    assert stored.status_code == 200 and stored.body["is_existing"] is True
    assert world.media.released == [evidence] and world.outbox.events == []


def test_a_conflict_without_an_open_case_is_not_hidden() -> None:
    cases = FakeCases(conflict=True)

    async def no_existing(*args: Any) -> None:
        return None

    cases.find_open_report = no_existing  # type: ignore[method-assign]
    world = _world(cases=cases)

    with pytest.raises(OpenCaseConflictError):
        _execute(world, _command())


def test_the_platform_has_no_snapshot_and_no_group() -> None:
    world = _world()

    stored = _execute(
        world,
        _command(target_type=TargetType.PLATFORM, target_id=None, category=Category.R15),
    )

    case, snapshot, _ = world.cases.added[0]
    assert stored.status_code == 201 and snapshot is None
    assert (case.target_id, case.target_owner_user_id, case.snapshot_id) == (None, None, None)
    assert case.severity is None and case.triage_due_at == NOW + timedelta(hours=48)
    assert world.cases.grouped == [] and world.reader.calls == []
    assert world.outbox.events[0].payload["target_title"] == "Kezin"


def test_evidence_is_attached_to_the_case_and_linked() -> None:
    evidence = (uuid4(), uuid4())
    world = _world()

    _execute(world, _command(evidence_media_ids=evidence))

    case, _, linked = world.cases.added[0]
    assert world.media.attached == [(REPORTER, evidence, "report_evidence", "reports", case.id)]
    assert linked == evidence


def test_an_evidence_image_the_media_module_refuses_fails_the_report() -> None:
    world = _world(media=FakeMedia(reject=True))

    with pytest.raises(ReportEvidenceInvalidError):
        _execute(world, _command(evidence_media_ids=(uuid4(),)))

    assert world.uow.commits == 0 and world.outbox.events == []


def test_a_missing_target_is_not_found() -> None:
    world = _world()
    world.reader.snapshot_result = None

    with pytest.raises(ReportTargetNotFoundError):
        _execute(world, _command())

    assert world.uow.commits == 0


def test_reporting_own_content_is_refused() -> None:
    world = _world(_snapshot(owner=REPORTER))

    with pytest.raises(CannotReportOwnContentError):
        _execute(world, _command())

    assert world.cases.added == []


def test_a_removed_target_still_gets_a_case() -> None:
    snapshot = ModerationTargetSnapshot(
        target_type="user",
        target_id=TARGET,
        owner_user_id=OWNER,
        title="Deleted",
        payload={},
        media_ids=(),
        is_removed=True,
    )

    assert _execute(_world(snapshot), _command()).status_code == 201


def test_field_rules_run_before_the_target_is_read() -> None:
    world = _world()

    with pytest.raises(ReportCategoryNotAllowedError):
        _execute(world, _command(category=Category.R15))

    assert world.reader.calls == [] and world.cases.lookups == 0


def test_the_offline_date_is_stored_only_for_an_offline_meeting() -> None:
    world = _world()

    _execute(world, _command(happened_offline=True, offline_date=date(2026, 11, 30)))
    _execute(world, _command(happened_offline=False, offline_date=date(2026, 11, 30)))

    assert [c.offline_date for c, _, _ in world.cases.added] == [date(2026, 11, 30), None]
    assert CaseKind.REPORT == world.cases.added[0][0].kind


def test_an_image_rights_objection_hides_the_image_in_the_report_transaction() -> None:
    world = _world(_snapshot(target_type="avatar"))

    _execute(
        world,
        _command(
            target_type=TargetType.AVATAR,
            category=Category.R13,
            is_depicted_person=True,
        ),
    )

    assert world.actions is not None
    (hide,) = world.actions.added
    assert hide.action_type.value == "hide_profile_photo" and hide.actor_kind.value == "system"
    assert (hide.rule_code, hide.subject_user_id, hide.target_id) == ("R13", OWNER, TARGET)
    assert hide.case_id == world.cases.added[0][0].id
    assert [e.name for e in world.outbox.events] == [
        "reports.case.created",
        "reports.moderation_action.applied",
    ]


def test_a_report_without_the_statement_or_a_duplicate_hides_nothing() -> None:
    world = _world(_snapshot(target_type="avatar"))
    _execute(world, _command(target_type=TargetType.AVATAR, category=Category.R13))
    assert world.actions is not None and world.actions.added == []
