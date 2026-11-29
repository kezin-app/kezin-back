"""The derived account status has one writer (AD-10; users.md §2.1a; security.md).

`status`, `status_until`, `status_reason_code` and `status_case_id` of `users` are written only
by `AccountHoldRepository.write_derived_status`, and only `apply_account_hold` calls it. This
policy parses every file under `app/` and fails on any other write.
"""

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
APP_DIRECTORY = BACKEND_ROOT / "app"
STATUS_COLUMNS = frozenset({"status", "status_until", "status_reason_code", "status_case_id"})
USERS_MODEL = "UserModel"
WRITER_METHOD = "write_derived_status"
WRITER_FILE = Path(
    "app/modules/users/infrastructure/persistence/sqlalchemy_account_hold_repository.py"
)
CALLER_FILE = Path("app/modules/users/application/operations/apply_account_hold_operation.py")
RAW_STATUS_UPDATE = re.compile(r"\bupdate\s+users\b[^;]*\bstatus", re.IGNORECASE | re.DOTALL)


def _is_users_model(node: ast.AST) -> bool:
    """`UserModel` itself, or `UserModel.__table__`."""
    if isinstance(node, ast.Name):
        return node.id == USERS_MODEL
    return (
        isinstance(node, ast.Attribute) and node.attr == "__table__" and _is_users_model(node.value)
    )


def _statement_verb(function: ast.expr) -> str | None:
    if isinstance(function, ast.Name):
        return function.id
    if isinstance(function, ast.Attribute):
        return function.attr
    return None


def _targets_users_model(node: ast.AST) -> bool:
    """True when the expression builds an update or insert of `users`: `update(UserModel)`,
    `sa.update(UserModel)`, `sqlalchemy.insert(UserModel)` or `UserModel.__table__.update()`."""
    for inner in ast.walk(node):
        if not isinstance(inner, ast.Call) or _statement_verb(inner.func) not in {
            "update",
            "insert",
        }:
            continue
        if any(_is_users_model(arg) for arg in inner.args):
            return True
        if isinstance(inner.func, ast.Attribute) and _is_users_model(inner.func.value):
            return True
    return False


def _column_key(key: ast.expr | None) -> str | None:
    """A dict key naming a status column: `"status"`, `UserModel.status` or
    `UserModel.__table__.c.status`."""
    if isinstance(key, ast.Constant) and key.value in STATUS_COLUMNS:
        return str(key.value)
    if isinstance(key, ast.Attribute) and key.attr in STATUS_COLUMNS:
        owner = key.value
        if isinstance(owner, ast.Attribute) and owner.attr == "c":
            owner = owner.value
        if _is_users_model(owner):
            return key.attr
    return None


def _written_columns(call: ast.Call) -> set[str]:
    columns = {keyword.arg for keyword in call.keywords if keyword.arg in STATUS_COLUMNS}
    for argument in call.args:
        if isinstance(argument, ast.Dict):
            columns |= {column for key in argument.keys if (column := _column_key(key)) is not None}
    return {column for column in columns if column is not None}


@dataclass
class StatusWriteFinder(ast.NodeVisitor):
    relative: Path
    mentions_users_model: bool
    violations: list[str] = field(default_factory=list)
    _functions: list[str] = field(default_factory=list)

    def _in_writer(self) -> bool:
        return self.relative == WRITER_FILE and WRITER_METHOD in self._functions

    def _report(self, node: ast.AST, what: str) -> None:
        if not self._in_writer():
            self.violations.append(f"{self.relative}:{getattr(node, 'lineno', 0)}: {what}")

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._functions.append(node.name)
        self.generic_visit(node)
        self._functions.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._functions.append(node.name)
        self.generic_visit(node)
        self._functions.pop()

    def visit_Call(self, node: ast.Call) -> None:
        function = node.func
        if isinstance(function, ast.Name) and function.id == USERS_MODEL:
            for column in sorted(_written_columns(node)):
                self._report(node, f"{USERS_MODEL}({column}=...) writes a derived status column")
        if (
            isinstance(function, ast.Attribute)
            and function.attr in {"values", "ordered_values"}
            and _targets_users_model(function.value)
        ):
            for column in sorted(_written_columns(node)):
                self._report(node, f"a users statement writes the derived column {column}")
        if isinstance(function, ast.Name) and function.id == "setattr" and len(node.args) >= 2:
            name = node.args[1]
            if isinstance(name, ast.Constant) and name.value in STATUS_COLUMNS:
                self._report(node, f"setattr writes {name.value}")
        if (
            isinstance(function, ast.Attribute)
            and function.attr == WRITER_METHOD
            and self.relative != CALLER_FILE
        ):
            self.violations.append(
                f"{self.relative}:{node.lineno}: {WRITER_METHOD} is called outside "
                "apply_account_hold"
            )
        self.generic_visit(node)

    def _check_targets(self, targets: list[ast.expr], node: ast.AST) -> None:
        for target in targets:
            for inner in ast.walk(target):
                if (
                    isinstance(inner, ast.Attribute)
                    and inner.attr in STATUS_COLUMNS
                    and isinstance(inner.ctx, ast.Store)
                    and (self.mentions_users_model or inner.attr != "status")
                ):
                    self._report(node, f"assigns .{inner.attr}")

    def visit_Assign(self, node: ast.Assign) -> None:
        self._check_targets(node.targets, node)
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self._check_targets([node.target], node)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._check_targets([node.target], node)
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and RAW_STATUS_UPDATE.search(node.value):
            self._report(node, "raw SQL updates the users status")


def status_write_violations(source: str, relative: Path) -> list[str]:
    tree = ast.parse(source, filename=str(relative))
    mentions = any(isinstance(node, ast.Name) and node.id == USERS_MODEL for node in ast.walk(tree))
    finder = StatusWriteFinder(relative, mentions)
    finder.visit(tree)
    return finder.violations


def _app_violations() -> list[str]:
    violations: list[str] = []
    for path in sorted(APP_DIRECTORY.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        relative = path.relative_to(BACKEND_ROOT)
        violations.extend(status_write_violations(path.read_text(encoding="utf-8"), relative))
    return violations


def test_only_write_derived_status_writes_the_status_columns_in_app() -> None:
    assert _app_violations() == []


def test_the_writer_and_its_only_caller_exist() -> None:
    writer = (BACKEND_ROOT / WRITER_FILE).read_text(encoding="utf-8")
    caller = (BACKEND_ROOT / CALLER_FILE).read_text(encoding="utf-8")

    assert f"async def {WRITER_METHOD}(" in writer
    assert f".{WRITER_METHOD}(" in caller


ELSEWHERE = Path("app/modules/users/application/use_cases/synthetic.py")


@pytest.mark.parametrize(
    "source",
    [
        "UserModel(id=1, status='banned')",
        "update(UserModel).where(UserModel.id == 1).values(status_until=None)",
        "stmt = update(UserModel).values({'status_reason_code': 'P3'})",
        "insert(UserModel).values(status_case_id=None)",
        "row = select(UserModel)\nrow.status = 'deleted'",
        "account.status_until = None",
        "setattr(row, 'status', 'banned')",
        "text('UPDATE users SET status = :status')",
        "async def f(holds):\n    await holds.write_derived_status(1, 2, 3)",
        "sa.update(UserModel).values(status='banned')",
        "sqlalchemy.insert(UserModel).values(status_until=None)",
        "UserModel.__table__.update().values(status='deleted')",
        "update(UserModel).values({UserModel.status: 'banned'})",
        "update(UserModel).values({UserModel.__table__.c.status_case_id: None})",
    ],
)
def test_a_status_write_outside_the_writer_is_found(source: str) -> None:
    assert status_write_violations(source, ELSEWHERE) != []


@pytest.mark.parametrize(
    "source",
    [
        "UserDeletionModel(status='sign_in_blocked')",
        "update(UserDeletionModel).values(status='completed')",
        "AccountSummary(status='active')",
        "deletion.status = 'completed'",
        "update(UserModel).values(display_name='Aliya')",
    ],
)
def test_other_writes_are_not_reported(source: str) -> None:
    assert status_write_violations(source, ELSEWHERE) == []


def test_the_writer_method_may_write_and_its_caller_may_call() -> None:
    writer_source = (
        "class Repository:\n"
        "    async def write_derived_status(self):\n"
        "        update(UserModel).values(status='banned')\n"
    )
    caller_source = "async def apply(holds):\n    await holds.write_derived_status(1, 2, 3)\n"

    assert status_write_violations(writer_source, WRITER_FILE) == []
    assert status_write_violations(caller_source, CALLER_FILE) == []
