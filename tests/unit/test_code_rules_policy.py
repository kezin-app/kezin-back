from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tool" / "ci"))

import code_rules  # noqa: E402

INTEGRATION_TEST = "import pytest\n\npytestmark = pytest.mark.integration\n"


def write_repository(root: Path, files: dict[str, str]) -> Path:
    for directory in ("app", "tests"):
        (root / directory).mkdir(parents=True, exist_ok=True)
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


@pytest.mark.parametrize(
    ("relative", "content"),
    [
        ("app/worker.py", "import procrastinate\n"),
        ("app/core/jobs.py", "from procrastinate import App\n"),
        ("app/core/outbox/dispatcher.py", "import psycopg\n"),
        ("app/core/middleware.py", "from fastapi import HTTPException\n"),
        ("app/common/localization/service.py", "def translate(message_key: str) -> str: ...\n"),
        ("app/modules/events/api/router.py", "from fastapi import APIRouter\n"),
        ("tests/events/integration/test_event_api_integration.py", INTEGRATION_TEST),
        ("tests/common/test_outbox_integration.py", INTEGRATION_TEST),
        ("tests/events/domain/test_capacity.py", "def test_capacity() -> None: ...\n"),
        ("tests/events/integration/fakes.py", ""),
    ],
)
def test_allowed_code_has_no_violations(tmp_path: Path, relative: str, content: str) -> None:
    assert code_rules.check_repository(write_repository(tmp_path, {relative: content})) == []


@pytest.mark.parametrize(
    ("relative", "content", "expected"),
    [
        (
            "app/modules/events/application/jobs.py",
            "import procrastinate\n",
            "only the worker files import procrastinate",
        ),
        (
            "app/core/database.py",
            "from psycopg.rows import dict_row\n",
            "only the worker files import psycopg",
        ),
        (
            "app/modules/events/api/router.py",
            "from fastapi import HTTPException\n",
            "never HTTPException",
        ),
        (
            "app/modules/events/application/use_cases/create_event.py",
            "from starlette.exceptions import HTTPException as StarletteHTTPException\n",
            "never HTTPException",
        ),
        (
            "app/modules/events/api/router.py",
            "from app.common.localization.service import translate as _\n",
            "import under a clear name, not '_'",
        ),
        (
            "app/main.py",
            "app = object()\n\n\n@app.on_event('startup')\nasync def start() -> None: ...\n",
            "use a lifespan context manager",
        ),
        (
            "tests/events/integration/test_event_api.py",
            INTEGRATION_TEST,
            "a test in an integration folder ends in _integration.py",
        ),
        (
            "tests/events/api/test_event_api_integration.py",
            "def test_event_api() -> None: ...\n",
            "an integration test carries pytest.mark.integration",
        ),
        (
            "tests/events/api/test_event_api.py",
            "import pytest\n\n\n@pytest.mark.integration\ndef test_event_api() -> None: ...\n",
            "a test with pytest.mark.integration ends in _integration.py",
        ),
    ],
)
def test_violations(tmp_path: Path, relative: str, content: str, expected: str) -> None:
    violations = code_rules.check_repository(write_repository(tmp_path, {relative: content}))

    assert len(violations) == 1
    assert violations[0].startswith(relative)
    assert expected in violations[0]


def test_repository_passes_the_check() -> None:
    assert code_rules.check_repository(Path(__file__).resolve().parents[2]) == []


def test_main_reports_the_result(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_repository(tmp_path, {"app/core/database.py": "import psycopg\n"})

    assert code_rules.main(["--root", str(tmp_path)]) == 1
    assert "1 violation(s)" in capsys.readouterr().err
