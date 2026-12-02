from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tool" / "ci"))

import module_structure  # noqa: E402

VALID_MODULE: dict[str, str] = {
    "__init__.py": "",
    "api/router.py": "from app.modules.events.application.use_cases.create_event import "
    "CreateEventUseCase\n",
    "api/schemas.py": "",
    "api/dependencies.py": "from app.modules.events.infrastructure.persistence."
    "sqlalchemy_repositories import SqlAlchemyEventRepository\n",
    "api/errors.py": "ERROR_STATUS: dict[str, int] = {}\n",
    "application/dto.py": "",
    "application/jobs.py": "",
    "application/subscribers.py": "",
    "application/use_cases/create_event.py": (
        "from app.modules.events.application.operations.notify_participants_operation import "
        "notify_participants\n"
        "from app.modules.events.domain.interfaces.repositories import EventRepository\n\n\n"
        "class CreateEventUseCase:\n    pass\n"
    ),
    "application/operations/notify_participants_operation.py": (
        "async def notify_participants() -> None:\n    pass\n"
    ),
    "application/mappers/event_card_mapper.py": "def event_card() -> None:\n    pass\n",
    "application/texts/push_reminder_text.py": "def push_reminder_text() -> str:\n    return ''\n",
    "domain/entities.py": "",
    "domain/enums.py": "",
    "domain/exceptions.py": "",
    "domain/events.py": "",
    "domain/rules/capacity.py": "def has_free_seat() -> bool:\n    return True\n",
    "domain/interfaces/repositories.py": "class EventRepository:\n    pass\n",
    "domain/interfaces/stores.py": "class SeatStore:\n    pass\n",
    "domain/interfaces/integrations.py": "class CoverStorage:\n    pass\n",
    "infrastructure/persistence/sqlalchemy_models.py": "import sqlalchemy\n",
    "infrastructure/persistence/sqlalchemy_repositories.py": (
        "from app.modules.events.domain.interfaces.repositories import EventRepository\n\n\n"
        "class SqlAlchemyEventRepository(EventRepository):\n    pass\n"
    ),
    "infrastructure/redis/redis_seat_store.py": "class RedisSeatStore:\n    pass\n",
    "infrastructure/integrations/s3_cover_storage.py": "class S3CoverStorage:\n    pass\n",
    "public/event_summary_reader.py": (
        "from app.modules.events.infrastructure.persistence.sqlalchemy_models import x\n\n\n"
        "class EventsEventSummaryReader:\n    pass\n"
    ),
    "public/event_cancellation_service.py": (
        "from app.modules.events.domain.interfaces.repositories import EventRepository\n\n\n"
        "class EventsEventCancellationService:\n    pass\n"
    ),
}


def write_module(root: Path, files: dict[str, str], name: str = "events") -> Path:
    module_dir = root / "app" / "modules" / name
    for relative, content in files.items():
        path = module_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return module_dir


def violations_of(tmp_path: Path, extra: dict[str, str]) -> list[str]:
    return module_structure.check_module(write_module(tmp_path, VALID_MODULE | extra))


def test_one_repository_file_per_aggregate_is_allowed(tmp_path: Path) -> None:
    extra = {
        "infrastructure/persistence/sqlalchemy_event_hold_repository.py": "",
        "infrastructure/persistence/sqlalchemy_cover_repository.py": "",
    }

    assert violations_of(tmp_path, extra) == []


def test_one_admin_router_file_per_resource_is_allowed(tmp_path: Path) -> None:
    extra = {"api/admin_users_router.py": "", "api/admin_age_reviews_router.py": ""}

    assert violations_of(tmp_path, extra) == []


def test_an_admin_router_file_must_follow_the_name_pattern(tmp_path: Path) -> None:
    assert violations_of(tmp_path, {"api/admin_router.py": ""}) != []


def test_valid_module_has_no_violations(tmp_path: Path) -> None:
    assert module_structure.check_module(write_module(tmp_path, VALID_MODULE)) == []


@pytest.mark.parametrize(
    ("relative", "expected"),
    [
        ("router.py", "file is not part of the module layout"),
        ("application/sessions.py", "file is not part of the module layout"),
        ("application/ports/session_service.py", "file is not part of the module layout"),
        ("domain/services.py", "file is not part of the module layout"),
        ("infrastructure/jwt_token_signer.py", "file is not part of the module layout"),
        ("infrastructure/persistence/models.py", "file is not part of the module layout"),
        ("application/operations/notify_participants.py", "<verb>_<noun>_operation.py"),
        ("application/use_cases/cancel_event_operation.py", "<verb>_<noun>.py"),
        ("application/mappers/event_card.py", "<target>_mapper.py"),
        ("application/texts/reminder.py", "<channel>_<purpose>_text.py"),
        ("infrastructure/redis/seat_store.py", "redis_<name>_store.py"),
        ("infrastructure/integrations/jwt_token_service.py", "never ending in _service"),
        ("public/event_summary.py", "<capability>_reader.py or <capability>_service.py"),
        ("domain/rules/utils.py", "name is banned inside a module"),
        ("domain/rules/date_helpers.py", "name is banned inside a module"),
        ("domain/rules/new_capacity.py", "must not carry a state or a version"),
        ("domain/rules/capacity_v2.py", "must not carry a state or a version"),
        ("domain/rules/events_capacity.py", "must not repeat the module name 'events'"),
        ("domain/rules/SeatLimit.py", "must be lowercase snake_case"),
        ("domain/rules/notes.txt", "only Python files belong in a module"),
    ],
)
def test_layout_and_naming_violations(tmp_path: Path, relative: str, expected: str) -> None:
    violations = violations_of(tmp_path, {relative: ""})

    assert any(relative in violation and expected in violation for violation in violations)


@pytest.mark.parametrize(
    ("relative", "content", "expected"),
    [
        (
            "application/use_cases/cancel_event.py",
            "class Cancel:\n    pass\n",
            "must define the class CancelEventUseCase",
        ),
        (
            "application/operations/release_seat_operation.py",
            "def release() -> None:\n    pass\n",
            "must define the function release_seat",
        ),
        (
            "public/event_summary_reader.py",
            "class Summary:\n    pass\n",
            "must define a class ending in Reader",
        ),
        (
            "infrastructure/integrations/s3_cover_storage.py",
            "class S3CoverStorageService:\n    pass\n",
            "must not end in Service",
        ),
        (
            "domain/interfaces/integrations.py",
            "class CoverStorageService:\n    pass\n",
            "must not end in Service",
        ),
    ],
)
def test_content_violations(tmp_path: Path, relative: str, content: str, expected: str) -> None:
    violations = violations_of(tmp_path, {relative: content})

    assert any(relative in violation and expected in violation for violation in violations)


@pytest.mark.parametrize(
    ("relative", "content", "expected"),
    [
        (
            "domain/entities.py",
            "from sqlalchemy import select\n",
            "domain must not import sqlalchemy",
        ),
        ("domain/entities.py", "import pydantic\n", "domain must not import pydantic"),
        (
            "application/dto.py",
            "from fastapi import Request\n",
            "application must not import fastapi",
        ),
        (
            "domain/rules/capacity.py",
            "from app.modules.events.application.dto import x\n",
            "domain must not import application",
        ),
        (
            "domain/rules/capacity.py",
            "from ...infrastructure.persistence import sqlalchemy_models\n",
            "domain must not import infrastructure",
        ),
        (
            "application/dto.py",
            "from app.modules.events import infrastructure\n",
            "application must not import infrastructure",
        ),
        (
            "application/dto.py",
            "from app.modules.events.api.schemas import x\n",
            "application must not import api",
        ),
        (
            "infrastructure/redis/redis_seat_store.py",
            "from app.modules.events.application.dto import x\n",
            "infrastructure must not import application",
        ),
        (
            "public/event_cancellation_service.py",
            "from app.modules.events.infrastructure.persistence.sqlalchemy_models import x\n\n\n"
            "class EventsEventCancellationService:\n    pass\n",
            "public may import infrastructure only as a reader",
        ),
        (
            "public/event_summary_reader.py",
            "from app.modules.events.infrastructure.redis.redis_seat_store import x\n\n\n"
            "class EventsEventSummaryReader:\n    pass\n",
            "public may import infrastructure only as a reader",
        ),
        (
            "api/router.py",
            "from app.modules.events.application.operations.notify_participants_operation import "
            "notify_participants\n",
            "only use cases import application/operations",
        ),
    ],
)
def test_import_violations(tmp_path: Path, relative: str, content: str, expected: str) -> None:
    violations = violations_of(tmp_path, {relative: content})

    assert any(relative in violation and expected in violation for violation in violations)


def test_unknown_folder_is_reported(tmp_path: Path) -> None:
    violations = violations_of(tmp_path, {"application/ports/session_service.py": ""})

    assert any(
        violation.endswith("application/ports: folder is not part of the module layout")
        for violation in violations
    )


def test_private_file_skips_the_name_pattern(tmp_path: Path) -> None:
    assert violations_of(tmp_path, {"application/use_cases/_pagination.py": ""}) == []


def test_legacy_modules_are_skipped_and_others_are_checked(tmp_path: Path) -> None:
    write_module(tmp_path, {"router.py": ""}, name="auth")
    write_module(tmp_path, VALID_MODULE | {"router.py": ""}, name="events")

    violations, checked = module_structure.check_modules(
        tmp_path / "app" / "modules", frozenset({"auth"})
    )

    assert checked == ["events"]
    assert len(violations) == 1
    assert "events/router.py" in violations[0]


def test_legacy_entry_without_a_module_is_reported(tmp_path: Path) -> None:
    write_module(tmp_path, VALID_MODULE)

    violations, _ = module_structure.check_modules(
        tmp_path / "app" / "modules", frozenset({"auth"})
    )

    assert violations == [
        f"{tmp_path / 'app' / 'modules' / 'auth'}: module does not exist; "
        "remove it from LEGACY_MODULES"
    ]


def test_repository_modules_pass_the_check() -> None:
    repository_root = Path(__file__).resolve().parents[2]

    violations, _ = module_structure.check_modules(repository_root / "app" / "modules")

    assert violations == []


def test_main_reports_the_result(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_module(tmp_path, VALID_MODULE | {"router.py": ""})
    write_module(tmp_path, {"__init__.py": ""}, name="auth")
    write_module(tmp_path, {"__init__.py": ""}, name="users")

    assert module_structure.main(["--modules-root", str(tmp_path / "app" / "modules")]) == 1
    assert "1 violation(s)" in capsys.readouterr().err
