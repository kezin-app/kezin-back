#!/usr/bin/env python3
"""Check that business modules follow the module structure and file naming rules.

The rules are written in `.claude/rules/module-structure.md`. A module listed in
`LEGACY_MODULES` still uses the older layout and is skipped until it is migrated.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

LEGACY_MODULES: frozenset[str] = frozenset()

MODULES_PACKAGE = ("app", "modules")
INIT_FILE = "__init__.py"
IGNORED_DIRECTORIES = frozenset({"__pycache__"})

# Folder (relative to the module) -> the only files allowed in it, besides `__init__.py`.
FIXED_FILES: dict[tuple[str, ...], frozenset[str]] = {
    (): frozenset(),
    ("api",): frozenset({"router.py", "schemas.py", "dependencies.py", "errors.py"}),
    # `jobs` and `subscribers` are single files, or packages of `<topic>.py` files once a module
    # has many reactions (notifications).
    ("application",): frozenset({"dto.py", "jobs.py", "subscribers.py"}),
    ("domain",): frozenset({"entities.py", "enums.py", "exceptions.py", "events.py"}),
    ("domain", "interfaces"): frozenset({"repositories.py", "stores.py", "integrations.py"}),
    ("infrastructure",): frozenset(),
    ("infrastructure", "persistence"): frozenset(
        {"sqlalchemy_models.py", "sqlalchemy_repositories.py"}
    ),
}

# Folder -> the only sub-folders allowed in it.
SUBFOLDERS: dict[tuple[str, ...], frozenset[str]] = {
    (): frozenset({"api", "application", "domain", "infrastructure", "public"}),
    ("application",): frozenset(
        {"use_cases", "operations", "mappers", "texts", "jobs", "subscribers"}
    ),
    ("domain",): frozenset({"rules", "interfaces"}),
    ("infrastructure",): frozenset({"persistence", "redis", "integrations"}),
}

# `infrastructure/persistence` may hold one `sqlalchemy_<aggregate>_repository.py` per aggregate
# instead of the single `sqlalchemy_repositories.py` once that file grows too large.
AGGREGATE_REPOSITORY_FILE = re.compile(r"^sqlalchemy_[a-z0-9]+(?:_[a-z0-9]+)*_repository\.py$")

# `api` may hold one `admin_<resource>_router.py` per admin resource next to `router.py`.
ADMIN_ROUTER_FILE = re.compile(r"^admin_[a-z0-9]+(?:_[a-z0-9]+)*_router\.py$")

WORDS = r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*"
SNAKE_CASE = re.compile(rf"^_?{WORDS}$")

# Folder -> (pattern of the file stem, how the rule reads). Files starting with `_` are private.
PATTERN_FOLDERS: dict[tuple[str, ...], tuple[re.Pattern[str], str]] = {
    ("application", "use_cases"): (
        re.compile(rf"^(?!.*_(?:operation|mapper|text|use_case)$){WORDS}_[a-z0-9]+$"),
        "<verb>_<noun>.py",
    ),
    ("application", "operations"): (
        re.compile(rf"^{WORDS}_[a-z0-9]+_operation$"),
        "<verb>_<noun>_operation.py",
    ),
    ("application", "mappers"): (re.compile(rf"^{WORDS}_mapper$"), "<target>_mapper.py"),
    ("application", "texts"): (
        re.compile(rf"^{WORDS}_[a-z0-9]+_text$"),
        "<channel>_<purpose>_text.py",
    ),
    ("application", "jobs"): (re.compile(rf"^{WORDS}$"), "<topic>.py"),
    ("application", "subscribers"): (re.compile(rf"^{WORDS}$"), "<topic>.py"),
    ("domain", "rules"): (re.compile(rf"^{WORDS}$"), "<topic>.py"),
    ("infrastructure", "redis"): (re.compile(rf"^redis_{WORDS}_store$"), "redis_<name>_store.py"),
    ("infrastructure", "integrations"): (
        re.compile(rf"^(?!.*_service$){WORDS}_[a-z0-9]+$"),
        "<tech>_<name>.py, never ending in _service",
    ),
    ("public",): (
        re.compile(rf"^{WORDS}_(?:reader|service)$"),
        "<capability>_reader.py or <capability>_service.py",
    ),
}

BANNED_NAMES = frozenset(
    {"ports", "shared", "common", "utils", "helpers", "misc", "base", "manager", "handler"}
)
BANNED_SUFFIXES = ("_utils", "_helpers", "_manager", "_handler")
STATE_PREFIXES = ("new_", "old_", "tmp_")
STATE_SUFFIX = re.compile(r"_(?:v[0-9]+|final|copy)$")

FRAMEWORKS_FORBIDDEN_IN_DOMAIN = frozenset(
    {"fastapi", "starlette", "sqlalchemy", "pydantic", "redis"}
)

FRAMEWORKS_FORBIDDEN_IN_APPLICATION = frozenset({"fastapi", "starlette"})

# Layer -> layers of the same module it must not import.
FORBIDDEN_LAYERS: dict[str, frozenset[str]] = {
    "domain": frozenset({"api", "application", "infrastructure", "public"}),
    "application": frozenset({"api", "infrastructure", "public"}),
    "infrastructure": frozenset({"api", "application", "public"}),
    "public": frozenset({"api"}),
}


def _camel_case(stem: str) -> str:
    return "".join(word.capitalize() for word in stem.split("_"))


def _name_violations(stem: str, module: str) -> list[str]:
    violations = []
    plain = stem.lstrip("_")
    if not SNAKE_CASE.fullmatch(stem):
        violations.append("name must be lowercase snake_case")
    if plain in BANNED_NAMES or plain.endswith(BANNED_SUFFIXES):
        violations.append("name is banned inside a module; name the file by its role")
    if plain.startswith(STATE_PREFIXES) or STATE_SUFFIX.search(plain):
        violations.append("name must not carry a state or a version")
    if plain.startswith(f"{module}_"):
        violations.append(f"name must not repeat the module name '{module}'")
    return violations


def _layout_violations(module_dir: Path) -> list[str]:
    violations = []
    module = module_dir.name
    for directory in sorted([module_dir, *(p for p in module_dir.rglob("*") if p.is_dir())]):
        folder = directory.relative_to(module_dir).parts
        if IGNORED_DIRECTORIES.intersection(folder):
            continue
        for entry in sorted(directory.iterdir()):
            if entry.name.startswith(".") or entry.name in IGNORED_DIRECTORIES:
                continue
            if entry.is_dir():
                if entry.name not in SUBFOLDERS.get(folder, frozenset()):
                    violations.append(f"{entry}: folder is not part of the module layout")
                continue
            if entry.name == INIT_FILE:
                continue
            if entry.suffix != ".py":
                violations.append(f"{entry}: only Python files belong in a module")
                continue
            violations.extend(
                f"{entry}: {message}" for message in _name_violations(entry.stem, module)
            )
            if folder in PATTERN_FOLDERS:
                pattern, reading = PATTERN_FOLDERS[folder]
                if not entry.stem.startswith("_") and not pattern.fullmatch(entry.stem):
                    violations.append(f"{entry}: file name must be {reading}")
            elif (
                entry.name not in FIXED_FILES.get(folder, frozenset())
                and not (
                    folder == ("infrastructure", "persistence")
                    and AGGREGATE_REPOSITORY_FILE.fullmatch(entry.name)
                )
                and not (folder == ("api",) and ADMIN_ROUTER_FILE.fullmatch(entry.name))
            ):
                violations.append(f"{entry}: file is not part of the module layout")
    return violations


def _defined_names(tree: ast.Module) -> tuple[set[str], set[str]]:
    classes = {node.name for node in tree.body if isinstance(node, ast.ClassDef)}
    functions = {
        node.name for node in tree.body if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }
    return classes, functions


def _content_violations(path: Path, folder: tuple[str, ...], tree: ast.Module) -> list[str]:
    if path.name == INIT_FILE or path.stem.startswith("_"):
        return []
    classes, functions = _defined_names(tree)
    violations = []
    if folder == ("application", "use_cases"):
        expected = f"{_camel_case(path.stem)}UseCase"
        if expected not in classes:
            violations.append(f"{path}: must define the class {expected}")
    if folder == ("application", "operations"):
        expected = path.stem.removesuffix("_operation")
        if expected not in functions:
            violations.append(f"{path}: must define the function {expected}")
    if folder == ("public",):
        suffix = "Reader" if path.stem.endswith("_reader") else "Service"
        if not any(name.endswith(suffix) for name in classes):
            violations.append(f"{path}: must define a class ending in {suffix}")
    if folder == ("infrastructure", "integrations") or (
        folder == ("domain", "interfaces") and path.name == "integrations.py"
    ):
        violations.extend(
            f"{path}: class {name} must not end in Service; only writing ports are services"
            for name in sorted(classes)
            if name.endswith("Service")
        )
    return violations


def _imported_targets(
    tree: ast.Module, package: tuple[str, ...]
) -> list[tuple[int, tuple[str, ...]]]:
    targets: list[tuple[int, tuple[str, ...]]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets.extend((node.lineno, tuple(alias.name.split("."))) for alias in node.names)
        if not isinstance(node, ast.ImportFrom):
            continue
        named = tuple(node.module.split(".")) if node.module else ()
        if node.level == 0:
            base = named
        elif node.level - 1 > len(package):
            continue
        else:
            base = package[: len(package) - (node.level - 1)] + named
        targets.append((node.lineno, base))
        targets.extend((node.lineno, base + (alias.name,)) for alias in node.names)
    return targets


def _import_violations(
    path: Path, module: str, folder: tuple[str, ...], tree: ast.Module
) -> list[str]:
    if not folder:
        return []
    layer = folder[0]
    module_package = MODULES_PACKAGE + (module,)
    package = module_package + folder
    violations = []
    for line, target in _imported_targets(tree, package):
        where = f"{path}:{line}"
        if layer == "domain" and target[0] in FRAMEWORKS_FORBIDDEN_IN_DOMAIN:
            violations.append(f"{where}: domain must not import {target[0]}")
        if layer == "application" and target[0] in FRAMEWORKS_FORBIDDEN_IN_APPLICATION:
            violations.append(f"{where}: application must not import {target[0]}")
        if target[: len(module_package)] != module_package or len(target) <= len(module_package):
            continue
        imported = target[len(module_package) :]
        if imported[0] in FORBIDDEN_LAYERS.get(layer, frozenset()):
            violations.append(f"{where}: {layer} must not import {imported[0]}")
        if layer == "public" and imported[0] == "infrastructure":
            is_reader_query = path.stem.endswith("_reader") and imported[:2] == (
                "infrastructure",
                "persistence",
            )
            if not is_reader_query:
                violations.append(
                    f"{where}: public may import infrastructure only as a reader "
                    "querying infrastructure/persistence"
                )
        if imported[:2] == ("application", "operations") and folder != ("application", "use_cases"):
            violations.append(f"{where}: only use cases import application/operations")
    return sorted(set(violations))


def check_module(module_dir: Path) -> list[str]:
    violations = _layout_violations(module_dir)
    for path in sorted(module_dir.rglob("*.py")):
        folder = path.relative_to(module_dir).parts[:-1]
        if IGNORED_DIRECTORIES.intersection(folder):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        violations.extend(_content_violations(path, folder, tree))
        violations.extend(_import_violations(path, module_dir.name, folder, tree))
    return violations


def check_modules(
    modules_root: Path, legacy_modules: frozenset[str] = LEGACY_MODULES
) -> tuple[list[str], list[str]]:
    """Return the violations and the names of the modules that were checked."""
    present = {
        entry.name
        for entry in modules_root.iterdir()
        if entry.is_dir() and entry.name not in IGNORED_DIRECTORIES
    }
    violations = [
        f"{modules_root / name}: module does not exist; remove it from LEGACY_MODULES"
        for name in sorted(legacy_modules - present)
    ]
    checked = sorted(present - legacy_modules)
    for name in checked:
        violations.extend(check_module(modules_root / name))
    return violations, checked


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modules-root", type=Path, default=Path(*MODULES_PACKAGE))
    args = parser.parse_args(argv)
    violations, checked = check_modules(args.modules_root)
    for violation in violations:
        print(violation, file=sys.stderr)
    if violations:
        print(
            f"Module structure: {len(violations)} violation(s). "
            "See .claude/rules/module-structure.md.",
            file=sys.stderr,
        )
        return 1
    print(
        f"Module structure: {len(checked)} module(s) checked, "
        f"{len(LEGACY_MODULES)} legacy module(s) skipped."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
