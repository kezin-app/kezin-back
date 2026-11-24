from pathlib import Path

import pytest

from tests.module_boundaries import find_module_import_violations, owning_module

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MODULE_SOURCE = Path("app/modules/alpha/application/use_cases/do_something.py")
COMMON_SOURCE = Path("app/common/events/envelope.py")


def _violations_under(root: Path) -> list[str]:
    violations: list[str] = []
    for source_path in sorted((BACKEND_ROOT / root).rglob("*.py")):
        relative_path = source_path.relative_to(BACKEND_ROOT)
        violations.extend(
            find_module_import_violations(
                source_path.read_text(encoding="utf-8"),
                relative_path,
                owning_module(relative_path),
            )
        )
    return violations


def test_business_modules_do_not_import_each_other() -> None:
    assert list((BACKEND_ROOT / "app" / "modules").rglob("*.py"))

    assert _violations_under(Path("app/modules")) == []


def test_common_does_not_import_business_modules() -> None:
    assert list((BACKEND_ROOT / "app" / "common").rglob("*.py"))

    assert _violations_under(Path("app/common")) == []


@pytest.mark.parametrize(
    ("statement", "imported"),
    [
        ("from app.modules.beta.domain.entities import Thing", "app.modules.beta.domain.entities"),
        ("from app.modules.beta import domain", "app.modules.beta"),
        ("from app.modules import beta", "app.modules.beta"),
        ("from app.modules import alpha, beta", "app.modules.beta"),
        ("from app.modules import *", "app.modules.*"),
        ("from app import modules", "app.modules"),
        ("import app.modules.beta", "app.modules.beta"),
        ("import app.modules.beta.domain.entities as entities", "app.modules.beta.domain.entities"),
        ("import os, app.modules.beta.domain", "app.modules.beta.domain"),
        ("import app.modules", "app.modules"),
        ("from ....beta.domain import entities", "app.modules.beta.domain"),
        ("from .... import beta", "app.modules.beta"),
        ("from ..... import modules", "app.modules"),
    ],
)
def test_detector_reports_an_import_of_another_module(statement: str, imported: str) -> None:
    source = f"import os\n\n{statement}\n"

    assert find_module_import_violations(source, MODULE_SOURCE, "alpha") == [
        f"{MODULE_SOURCE}:3 imports {imported}"
    ]


def test_detector_reports_an_import_nested_in_a_function() -> None:
    source = "def load() -> None:\n    import app.modules.beta.domain\n"

    assert find_module_import_violations(source, MODULE_SOURCE, "alpha") == [
        f"{MODULE_SOURCE}:2 imports app.modules.beta.domain"
    ]


@pytest.mark.parametrize(
    "statement",
    [
        "from app.modules.alpha.domain.entities import Thing",
        "from app.modules import alpha",
        "import app.modules.alpha.domain.entities as entities",
        "from app.common.events import Envelope",
        "from app.core.database import Base",
        "from ...domain import entities",
        "from . import sibling",
        "from .... import alpha",
        "import modules.beta",
        "from sqlalchemy import select",
    ],
)
def test_detector_accepts_own_module_and_shared_imports(statement: str) -> None:
    assert find_module_import_violations(f"{statement}\n", MODULE_SOURCE, "alpha") == []


@pytest.mark.parametrize(
    ("statement", "imported"),
    [
        (
            "from app.modules.alpha.domain.entities import Thing",
            "app.modules.alpha.domain.entities",
        ),
        ("import app.modules.alpha", "app.modules.alpha"),
        ("import app.modules.alpha.domain as domain", "app.modules.alpha.domain"),
        ("from app.modules import alpha", "app.modules.alpha"),
        ("from ...modules.alpha import domain", "app.modules.alpha"),
    ],
)
def test_detector_reports_any_module_import_from_common(statement: str, imported: str) -> None:
    assert find_module_import_violations(f"{statement}\n", COMMON_SOURCE, None) == [
        f"{COMMON_SOURCE}:1 imports {imported}"
    ]


def test_detector_accepts_shared_imports_from_common() -> None:
    source = "from app.common.responses import x\nfrom . import y\nimport app.core.config\n"

    assert find_module_import_violations(source, COMMON_SOURCE, None) == []


@pytest.mark.parametrize(
    ("statement", "imported"),
    [
        ('importlib.import_module("app.modules.beta.domain")', "app.modules.beta.domain"),
        ('import_module("app.modules.beta")', "app.modules.beta"),
        ('import_module(name="app.modules.beta")', "app.modules.beta"),
        ('__import__("app.modules.beta.domain")', "app.modules.beta.domain"),
        ('builtins.__import__("app.modules.beta")', "app.modules.beta"),
        ('loaded = importlib.import_module("app.modules")', "app.modules"),
    ],
)
def test_detector_reports_a_constant_string_dynamic_import(statement: str, imported: str) -> None:
    assert find_module_import_violations(f"{statement}\n", MODULE_SOURCE, "alpha") == [
        f"{MODULE_SOURCE}:1 imports {imported}"
    ]


@pytest.mark.parametrize(
    "statement",
    [
        'importlib.import_module("app.modules.alpha.domain")',
        'importlib.import_module("app.common.events")',
        '__import__("json")',
        "importlib.import_module(module_name)",
        'registry.lookup("app.modules.beta")',
        'importlib.import_module(".sibling", package=__package__)',
    ],
)
def test_detector_accepts_other_dynamic_imports(statement: str) -> None:
    assert find_module_import_violations(f"{statement}\n", MODULE_SOURCE, "alpha") == []


def test_dynamic_import_of_a_module_from_common_is_reported() -> None:
    source = 'import importlib\n\nimportlib.import_module("app.modules.alpha")\n'

    assert find_module_import_violations(source, COMMON_SOURCE, None) == [
        f"{COMMON_SOURCE}:3 imports app.modules.alpha"
    ]


@pytest.mark.parametrize(
    ("source_path", "expected"),
    [
        ("app/modules/alpha/api/router.py", "alpha"),
        ("app/modules/alpha/__init__.py", "alpha"),
        ("app/modules/registry.py", None),
        ("app/modules/__init__.py", None),
        ("app/common/events/envelope.py", None),
    ],
)
def test_owning_module_is_the_package_below_the_modules_root(
    source_path: str,
    expected: str | None,
) -> None:
    assert owning_module(Path(source_path)) == expected


@pytest.mark.parametrize(
    "statement",
    ["from app.modules.alpha import api", "from . import alpha", "import app.modules.beta.api"],
)
def test_file_directly_under_the_modules_root_may_not_import_any_module(statement: str) -> None:
    source_path = Path("app/modules/registry.py")

    violations = find_module_import_violations(
        f"{statement}\n", source_path, owning_module(source_path)
    )

    assert len(violations) == 1
