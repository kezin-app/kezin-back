"""`events.state` has one writer (AD-16; `_lifecycle.md`).

Only `transition_event` calls `EventLifecycleRepository.write_state`, and no code outside the
lifecycle repository sets a `state` value on an `events` statement or row. The policy parses every
file under `app/`.
"""

import ast
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
APP_DIRECTORY = BACKEND_ROOT / "app"
WRITER_METHOD = "write_state"
CALLER_FILE = Path("app/modules/events/application/operations/transition_event_operation.py")
REPOSITORY_FILE = Path(
    "app/modules/events/infrastructure/persistence/sqlalchemy_event_lifecycle_repository.py"
)
EVENTS_MODEL = "EventModel"


def _names_events_model(node: ast.AST) -> bool:
    return any(isinstance(inner, ast.Name) and inner.id == EVENTS_MODEL for inner in ast.walk(node))


def state_write_violations(source: str, relative: Path) -> list[str]:
    violations: list[str] = []
    for node in ast.walk(ast.parse(source, filename=str(relative))):
        if not isinstance(node, ast.Call):
            continue
        function = node.func
        if isinstance(function, ast.Attribute) and function.attr == WRITER_METHOD:
            if relative != CALLER_FILE:
                violations.append(f"{relative}:{node.lineno}: {WRITER_METHOD} called here")
        sets_state = any(keyword.arg == "state" for keyword in node.keywords)
        constructs_model = isinstance(function, ast.Name) and function.id == EVENTS_MODEL
        updates_model = (
            isinstance(function, ast.Attribute)
            and function.attr in {"values", "ordered_values"}
            and _names_events_model(function.value)
        )
        if sets_state and (constructs_model or updates_model) and relative != REPOSITORY_FILE:
            violations.append(f"{relative}:{node.lineno}: sets events.state")
    return violations


def test_only_the_transition_operation_writes_the_event_state_in_app() -> None:
    violations: list[str] = []
    for path in sorted(APP_DIRECTORY.rglob("*.py")):
        relative = path.relative_to(BACKEND_ROOT)
        violations.extend(state_write_violations(path.read_text(encoding="utf-8"), relative))

    assert violations == []


def test_the_writer_and_its_only_caller_exist() -> None:
    assert f"async def {WRITER_METHOD}(" in (BACKEND_ROOT / REPOSITORY_FILE).read_text()
    assert f".{WRITER_METHOD}(" in (BACKEND_ROOT / CALLER_FILE).read_text()


@pytest.mark.parametrize(
    "source",
    [
        "await repository.write_state(1, 2, {}, 3)",
        "update(EventModel).where(EventModel.id == 1).values(state='hidden')",
        "EventModel(id=1, state='published')",
    ],
)
def test_a_state_write_elsewhere_is_found(source: str) -> None:
    elsewhere = Path("app/modules/events/application/use_cases/synthetic.py")

    assert state_write_violations(source, elsewhere) != []


def test_other_event_columns_are_not_reported() -> None:
    source = "update(EventModel).values(title='x', updated_at=now)"

    assert state_write_violations(source, Path("app/modules/events/x.py")) == []
