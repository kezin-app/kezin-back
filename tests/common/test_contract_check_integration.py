import shutil
import subprocess
from pathlib import Path

import pytest

from app.main import create_app
from tests.contract_schemas import (
    SYNTHETIC_TEMPLATE_SKIPS,
    WidgetWithoutName,
    contract_schema,
    served_schema,
)
from tool.contracts import contract_check
from tool.contracts.contract_check import (
    OASDIFF_IMAGE,
    check_contract,
    load_contract,
    render_report,
    run_oasdiff,
)

pytestmark = pytest.mark.integration

_DOCKER_TIMEOUT_SECONDS = 20


def _docker_succeeds(*arguments: str) -> bool:
    try:
        completed = subprocess.run(
            ["docker", *arguments],
            capture_output=True,
            check=False,
            timeout=_DOCKER_TIMEOUT_SECONDS,
        )
    except OSError, subprocess.TimeoutExpired:
        return False
    return completed.returncode == 0


@pytest.fixture(scope="module")
def oasdiff_image() -> str:
    if shutil.which("docker") is None or not _docker_succeeds("info"):
        pytest.skip("Docker is not available")
    if not _docker_succeeds("image", "inspect", OASDIFF_IMAGE):
        pytest.skip(f"{OASDIFF_IMAGE} is not pulled; run 'make contract-check' once to pull it")
    return OASDIFF_IMAGE


def test_current_tree_passes_the_contract_check(oasdiff_image: str) -> None:
    report = check_contract(load_contract(), create_app().openapi())

    assert report.passed, render_report(report)


def test_implemented_operation_equal_to_the_contract_passes(oasdiff_image: str) -> None:
    report = check_contract(
        contract_schema(), served_schema(with_template_routes=True), SYNTHETIC_TEMPLATE_SKIPS
    )

    assert report.breaking is not None
    assert report.passed, render_report(report)
    assert "compared 1, skipped 4" in render_report(report)


def test_dropped_required_response_field_fails_with_the_oasdiff_finding(
    oasdiff_image: str,
) -> None:
    report = check_contract(contract_schema(), served_schema(widget_model=WidgetWithoutName))

    assert not report.passed
    assert report.breaking is not None
    assert report.breaking.exit_code == 1
    rendered = render_report(report)
    assert "response-required-property-removed" in rendered
    assert "GET /v1/widgets/{widget_id}" in rendered
    assert "name" in report.breaking.output
    assert rendered.splitlines()[-1] == "Contract check failed."


def test_renamed_path_parameter_is_not_a_breaking_difference(oasdiff_image: str) -> None:
    report = check_contract(contract_schema(), served_schema(with_renamed_path_parameter=True))

    assert report.breaking is not None
    assert report.passed, render_report(report)


def test_breaking_difference_in_an_excluded_operation_is_skipped(oasdiff_image: str) -> None:
    served = served_schema(with_template_routes=True)
    compared_skips = (("GET", "/v1/users"), ("GET", "/health"), ("GET", "/health/ready"))

    excluded = check_contract(
        contract_schema(),
        served,
        skipped_operations=SYNTHETIC_TEMPLATE_SKIPS,
    )
    compared = check_contract(contract_schema(), served, skipped_operations=compared_skips)

    assert excluded.passed, render_report(excluded)
    assert not compared.passed
    assert "POST /v1/auth/login" in render_report(compared)


def test_unplanned_operation_fails_next_to_a_matching_operation(oasdiff_image: str) -> None:
    report = check_contract(contract_schema(), served_schema(with_unknown_route=True))

    assert not report.passed
    assert report.breaking is not None
    assert report.breaking.exit_code == 0
    assert "  POST /v1/unknown" in render_report(report).splitlines()


def test_changelog_lists_differences_without_failing(oasdiff_image: str) -> None:
    changelog = run_oasdiff(
        ("changelog",),
        contract_schema(),
        served_schema(widget_model=WidgetWithoutName, with_unknown_route=True),
    )

    assert changelog.exit_code == 0
    assert "response-required-property-removed" in changelog.output
    assert "/v1/unknown" in changelog.output


def test_changelog_accepts_the_committed_contract_copy(oasdiff_image: str) -> None:
    changelog = run_oasdiff(
        ("changelog",),
        contract_check.require_contract_copy(),
        create_app().openapi(),
    )

    assert changelog.exit_code == 0


def test_schema_oasdiff_cannot_load_is_a_tool_error(
    oasdiff_image: str,
    tmp_path: Path,
) -> None:
    broken_contract = tmp_path / "openapi.yaml"
    broken_contract.write_text("paths: [unclosed\n", encoding="utf-8")

    with pytest.raises(contract_check.ContractToolError, match="could not compare"):
        run_oasdiff(("changelog",), broken_contract, served_schema())
