import ast
from pathlib import Path

MODULES_PACKAGE = ("app", "modules")
_DYNAMIC_IMPORT_FUNCTIONS = frozenset({"import_module", "__import__"})


def _package_of(source_path: Path) -> tuple[str, ...]:
    return source_path.with_suffix("").parts[:-1]


def _import_from_base(node: ast.ImportFrom, package: tuple[str, ...]) -> tuple[str, ...] | None:
    named = tuple(node.module.split(".")) if node.module else ()
    if node.level == 0:
        return named
    ancestors_to_drop = node.level - 1
    if ancestors_to_drop > len(package):
        return None
    return package[: len(package) - ancestors_to_drop] + named


def _dynamic_import_targets(node: ast.Call) -> list[tuple[str, ...]]:
    function = node.func
    name = function.attr if isinstance(function, ast.Attribute) else getattr(function, "id", None)
    if name not in _DYNAMIC_IMPORT_FUNCTIONS:
        return []
    candidates = [*node.args[:1], *(keyword.value for keyword in node.keywords)]
    return [
        tuple(candidate.value.split("."))
        for candidate in candidates
        if isinstance(candidate, ast.Constant)
        and isinstance(candidate.value, str)
        and candidate.value
        and not candidate.value.startswith(".")
    ]


def owning_module(source_path: Path) -> str | None:
    parts = source_path.parts
    if parts[: len(MODULES_PACKAGE)] != MODULES_PACKAGE or len(parts) <= len(MODULES_PACKAGE) + 1:
        return None
    return parts[len(MODULES_PACKAGE)]


def _imported_targets(node: ast.AST, package: tuple[str, ...]) -> list[tuple[str, ...]]:
    if isinstance(node, ast.Call):
        return _dynamic_import_targets(node)
    if isinstance(node, ast.Import):
        return [tuple(alias.name.split(".")) for alias in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    base = _import_from_base(node, package)
    if base is None:
        return []
    if base in (MODULES_PACKAGE, MODULES_PACKAGE[:1]):
        return [base + (alias.name,) for alias in node.names]
    return [base]


def _is_forbidden(target: tuple[str, ...], allowed_module: str | None) -> bool:
    if target[: len(MODULES_PACKAGE)] != MODULES_PACKAGE:
        return False
    if allowed_module is None or len(target) == len(MODULES_PACKAGE):
        return True
    return target[len(MODULES_PACKAGE)] != allowed_module


def find_module_import_violations(
    source: str,
    source_path: Path,
    allowed_module: str | None,
) -> list[str]:
    package = _package_of(source_path)
    tree = ast.parse(source, filename=str(source_path))
    return [
        f"{source_path}:{node.lineno} imports {'.'.join(target)}"
        for node in ast.walk(tree)
        for target in _imported_targets(node, package)
        if _is_forbidden(target, allowed_module)
    ]
