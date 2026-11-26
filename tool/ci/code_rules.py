#!/usr/bin/env python3
"""Check the rules of `.claude/rules` that can be verified from the source code alone.

Each check names the rule file it enforces. Module layout, file names and layer imports
are checked separately by `module_structure.py`.
"""

from __future__ import annotations

import argparse
import ast
import sys
from collections.abc import Iterator
from pathlib import Path

IGNORED_DIRECTORIES = frozenset({"__pycache__"})

JOB_QUEUE_PACKAGES = frozenset({"psycopg", "procrastinate"})
JOB_QUEUE_FILES = frozenset(
    {
        Path("app/worker.py"),
        Path("app/core/jobs.py"),
        Path("app/core/outbox/dispatcher.py"),
    }
)
MODULES_DIRECTORY = Path("app/modules")
UNCLEAR_ALIASES = frozenset({"_", "N_"})
INTEGRATION_MARK = "integration"


def _python_files(root: Path, directory: str) -> Iterator[Path]:
    for path in sorted((root / directory).rglob("*.py")):
        if not IGNORED_DIRECTORIES.intersection(path.parts):
            yield path


def _imports(tree: ast.Module) -> Iterator[tuple[int, str, str, str | None]]:
    """Yield (line, package, imported name, alias) for every import in the file."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name, alias.name.rsplit(".", 1)[-1], alias.asname
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                yield node.lineno, node.module or "", alias.name, alias.asname


def _application_violations(relative: Path, tree: ast.Module) -> list[str]:
    violations = []
    for line, package, name, alias in _imports(tree):
        where = f"{relative}:{line}"
        if package.split(".")[0] in JOB_QUEUE_PACKAGES and relative not in JOB_QUEUE_FILES:
            violations.append(
                f"{where}: only the worker files import {package.split('.')[0]} (outbox-jobs.md)"
            )
        if name == "HTTPException" and MODULES_DIRECTORY in relative.parents:
            violations.append(
                f"{where}: a module raises ApplicationError, never HTTPException "
                "(error-handling.md)"
            )
        if alias in UNCLEAR_ALIASES:
            violations.append(
                f"{where}: import under a clear name, not '{alias}' (localization.md)"
            )
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "on_event":
            violations.append(
                f"{relative}:{node.lineno}: use a lifespan context manager, not on_event "
                "(reliability.md)"
            )
    return violations


def _uses_integration_mark(tree: ast.Module) -> bool:
    return any(
        isinstance(node, ast.Attribute)
        and node.attr == INTEGRATION_MARK
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "mark"
        for node in ast.walk(tree)
    )


def _test_violations(relative: Path, tree: ast.Module) -> list[str]:
    if not relative.name.startswith("test_"):
        return []
    named_integration = relative.stem.endswith("_integration")
    marked = _uses_integration_mark(tree)
    if "integration" in relative.parts[:-1] and not named_integration:
        return [
            f"{relative}: a test in an integration folder ends in _integration.py "
            "(integration-testing.md)"
        ]
    if named_integration and not marked:
        return [
            f"{relative}: an integration test carries pytest.mark.integration "
            "(integration-testing.md)"
        ]
    if marked and not named_integration:
        return [
            f"{relative}: a test with pytest.mark.integration ends in _integration.py "
            "(integration-testing.md)"
        ]
    return []


def _test_package_violations(root: Path) -> list[str]:
    """Every folder from `tests/` down to a test file is a package, so pytest imports each test
    file by its full dotted name and two modules may hold test files of the same name."""
    tests = root / "tests"
    missing: set[Path] = set()
    for path in _python_files(root, "tests"):
        if not path.name.startswith("test_"):
            continue
        folder = path.parent
        while folder != tests.parent:
            if not (folder / "__init__.py").exists():
                missing.add(folder.relative_to(root))
            folder = folder.parent
    return [
        f"{folder}: a folder that holds tests has an __init__.py (project-structure.md)"
        for folder in sorted(missing)
    ]


def check_repository(root: Path) -> list[str]:
    violations = _test_package_violations(root)
    for directory, check in (("app", _application_violations), ("tests", _test_violations)):
        for path in _python_files(root, directory):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            violations.extend(check(path.relative_to(root), tree))
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    violations = check_repository(args.root)
    for violation in violations:
        print(violation, file=sys.stderr)
    if violations:
        print(f"Code rules: {len(violations)} violation(s). See .claude/rules.", file=sys.stderr)
        return 1
    print("Code rules: no violations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
