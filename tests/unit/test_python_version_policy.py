import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHON_VERSION = (ROOT / ".python-version").read_text().strip()
MAJOR, MINOR = PYTHON_VERSION.split(".")[:2]


def test_dockerfile_base_image_matches_python_version_file() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text()

    assert re.findall(r"(?m)^FROM (\S+)", dockerfile) == [f"python:{PYTHON_VERSION}-slim"]


def test_ruff_and_mypy_target_the_python_version_file_series() -> None:
    tools = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]

    assert tools["ruff"]["target-version"] == f"py{MAJOR}{MINOR}"
    assert tools["mypy"]["python_version"] == f"{MAJOR}.{MINOR}"


def test_validation_workflow_reads_python_from_the_version_file() -> None:
    workflow = (ROOT / ".github" / "workflows" / "project-validation.yml").read_text()
    setup_python_steps = [
        step for step in re.split(r"(?m)^\s*- ", workflow) if "uses: actions/setup-python@" in step
    ]

    assert setup_python_steps
    for step in setup_python_steps:
        assert re.search(r"(?m)^\s+python-version-file: \.python-version$", step)
        assert not re.search(r"(?m)^\s+python-version:", step)
