"""`attendance_correction_logs` rows are immutable: there is no update or delete path
(attendances.md §2; BRQ-13 R13; BRQ-06 4.7). These tests fail as soon as one appears anywhere in
`app/`: an UPDATE or DELETE statement on the log model or table (SQLAlchemy core or raw SQL),
an ORM `session.delete` / `session.merge` in the module, an assignment to a log row's column,
or a repository method other than `add_correction_log` (insert) and `list_correction_logs`
(a plain SELECT, story 17-8) that touches the log."""

import ast
import inspect
import re
import textwrap
from pathlib import Path

from app.modules.attendances.domain.interfaces import repositories as repository_interfaces
from app.modules.attendances.infrastructure.persistence.sqlalchemy_attendance_record_repository import (  # noqa: E501
    SqlAlchemyAttendanceRecordRepository,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceCorrectionLogModel,
)

APP = Path(__file__).resolve().parents[3] / "app"
MODULE = APP / "modules" / "attendances"
LOG_MODEL = AttendanceCorrectionLogModel.__name__
LOG_TABLE = AttendanceCorrectionLogModel.__tablename__
RAW_WRITE = re.compile(
    rf"\b(update\s+\"?{LOG_TABLE}\b|delete\s+from\s+\"?{LOG_TABLE}\b|truncate\b[^;]*\b{LOG_TABLE}\b)",
    re.IGNORECASE,
)


def _sources(root: Path) -> list[tuple[Path, ast.Module]]:
    return [(path, ast.parse(path.read_text(), str(path))) for path in sorted(root.rglob("*.py"))]


def _names(node: ast.AST) -> set[str]:
    found: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            found.add(child.id)
        elif isinstance(child, ast.Attribute):
            found.add(child.attr)
        elif isinstance(child, ast.Constant) and isinstance(child.value, str):
            found.add(child.value)
    return found


def _called_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


def _is_session(node: ast.expr) -> bool:
    if isinstance(node, ast.Name):
        return "session" in node.id
    return isinstance(node, ast.Attribute) and "session" in node.attr


def test_no_update_or_delete_statement_targets_the_log() -> None:
    offenders = []
    for path, tree in _sources(APP):
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _called_name(node) in {"update", "delete"}:
                targets = set().union(*(_names(arg) for arg in node.args))
                if LOG_MODEL in targets or LOG_TABLE in targets:
                    offenders.append(f"{path}:{node.lineno}")
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if RAW_WRITE.search(node.value):
                    offenders.append(f"{path}:{node.lineno}")
    assert offenders == []


def test_the_module_never_deletes_or_merges_orm_rows_and_never_assigns_a_log_column() -> None:
    offenders = []
    log_columns = {column.name for column in AttendanceCorrectionLogModel.__table__.columns}
    for path, tree in _sources(MODULE):
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"delete", "merge"}
                and _is_session(node.func.value)
            ):
                offenders.append(f"{path}:{node.lineno} session.{node.func.attr}()")
            if isinstance(node, ast.Assign | ast.AugAssign):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Attribute) and target.attr in log_columns:
                        if path.name != "sqlalchemy_models.py":
                            offenders.append(f"{path}:{node.lineno} .{target.attr} =")
    assert offenders == []


def test_only_the_insert_and_the_read_touch_the_log_in_the_record_repository() -> None:
    touching = sorted(
        name
        for name, member in inspect.getmembers(SqlAlchemyAttendanceRecordRepository)
        if inspect.isfunction(member) and LOG_MODEL in inspect.getsource(member)
    )
    assert touching == ["add_correction_log", "list_correction_logs"]


def test_the_log_read_only_selects() -> None:
    source = inspect.getsource(SqlAlchemyAttendanceRecordRepository.list_correction_logs)
    called = {
        _called_name(node)
        for node in ast.walk(ast.parse(textwrap.dedent(source)))
        if isinstance(node, ast.Call)
    }
    assert "select" in called
    assert not called & {"update", "delete", "insert", "add", "merge", "execute", "flush"}


def test_no_repository_contract_offers_to_change_or_remove_log_rows() -> None:
    verbs = ("update", "delete", "remove", "edit", "change", "set", "replace", "purge")
    offenders = [
        f"{protocol.__name__}.{name}"
        for protocol in (
            member
            for _, member in inspect.getmembers(repository_interfaces, inspect.isclass)
            if member.__module__ == repository_interfaces.__name__
        )
        for name in vars(protocol)
        if "log" in name and any(verb in name for verb in verbs)
    ]
    assert offenders == []


def test_the_guard_detects_an_update_path() -> None:
    """The scan above must catch the statements it is meant to forbid."""
    sample = ast.parse(
        "update(AttendanceCorrectionLogModel).values(reason='x')\n"
        "delete(AttendanceCorrectionLogModel.__table__)\n"
        "text('DELETE FROM attendance_correction_logs WHERE id = :id')\n"
    )
    calls = [
        node
        for node in ast.walk(sample)
        if isinstance(node, ast.Call)
        and _called_name(node) in {"update", "delete"}
        and LOG_MODEL in set().union(*(_names(arg) for arg in node.args))
    ]
    raw = [
        node
        for node in ast.walk(sample)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and RAW_WRITE.search(node.value)
    ]
    assert (len(calls), len(raw)) == (2, 1)
