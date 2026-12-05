from pathlib import Path
from typing import Any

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
    CheckReport,
    ContractToolError,
    OasdiffResult,
    Operation,
    load_contract,
    operations,
    path_template,
    plan_comparison,
    plan_websockets,
    prune,
    render_report,
    unused_skips,
    verify_contract_copy,
)
from tool.contracts.contract_exclusions import (
    EXCLUDED_OPERATIONS,
    ROOT_OPERATIONS,
    SKIPPED_OPERATIONS,
    WEBSOCKET_OPERATIONS,
)
from tool.contracts.sync_contract import sync_contract

INITIAL_EXCLUSIONS = {
    ("POST", "/v1/auth/login"),
    ("POST", "/v1/auth/verify-email"),
    ("POST", "/v1/auth/refresh"),
    ("GET", "/v1/auth/sessions"),
    ("DELETE", "/v1/auth/sessions"),
    ("DELETE", "/v1/auth/sessions/{session_id}"),
    ("PATCH", "/v1/auth/device/notifications"),
    ("POST", "/v1/auth/logout"),
    ("GET", "/v1/users"),
    ("POST", "/v1/users/me/profile"),
    ("PUT", "/v1/users/me/avatar"),
    ("DELETE", "/v1/users/me/avatar"),
}
ERRORS_SOURCE = """# Error code registry

1 codes.

| code | HTTP | owner |
|---|---|---|
| WIDGET_NOT_FOUND | 404 | widgets |
"""
CONTRACT_SOURCE = "openapi: 3.1.0\ninfo: {title: Synthetic, version: 1.0.0}\npaths: {}\n"


def _described(listed: tuple[Operation, ...]) -> list[str]:
    return [operation.describe() for operation in listed]


def _contracts_folder(root: Path) -> Path:
    contracts_dir = root / "contracts"
    (contracts_dir / "data-model").mkdir(parents=True)
    (contracts_dir / "openapi.yaml").write_text(CONTRACT_SOURCE, encoding="utf-8")
    (contracts_dir / "data-model" / "_errors.md").write_text(ERRORS_SOURCE, encoding="utf-8")
    return contracts_dir


@pytest.fixture(autouse=True)
def _run_as_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    # An unreachable contracts folder only passes in CI; tests of the other branch unset it.
    monkeypatch.setenv("CI", "true")


def test_exclusion_list_only_shrinks_from_the_template_operations() -> None:
    assert len(INITIAL_EXCLUSIONS) == 12
    assert EXCLUDED_OPERATIONS == ()
    assert len(set(EXCLUDED_OPERATIONS)) == len(EXCLUDED_OPERATIONS)
    assert set(ROOT_OPERATIONS) == {("GET", "/health"), ("GET", "/health/ready")}
    assert SKIPPED_OPERATIONS == EXCLUDED_OPERATIONS + ROOT_OPERATIONS


def test_every_auth_operation_is_compared_with_the_contract() -> None:
    assert [path for _, path in EXCLUDED_OPERATIONS if not path.startswith("/v1/users")] == []


def test_every_skipped_operation_matches_a_served_route() -> None:
    assert unused_skips(create_app().openapi(), SKIPPED_OPERATIONS) == []


def test_skipped_operation_without_a_route_is_reported() -> None:
    served = served_schema(with_template_routes=True)
    listed = (
        ("POST", "/v1/auth/login"),
        ("GET", "/v1/auth/login"),
        ("GET", "/v1/users"),
        ("GET", "/v1/gone"),
    )

    assert unused_skips(served, listed) == [("GET", "/v1/auth/login"), ("GET", "/v1/gone")]


def test_real_application_serves_no_operation_the_committed_contract_lacks() -> None:
    plan = plan_comparison(load_contract(), create_app().openapi())

    assert _described(plan.unplanned) == []


def test_new_operation_next_to_an_excluded_one_is_not_skipped() -> None:
    served = served_schema(widget_model=None, with_template_routes=True)
    served["paths"]["/v1/auth/login"]["delete"] = {"responses": {"204": {"description": "ok"}}}
    served["paths"]["/v1/users/extra"] = {"get": {"responses": {"200": {"description": "ok"}}}}

    plan = plan_comparison(contract_schema(), served, SYNTHETIC_TEMPLATE_SKIPS)

    assert _described(plan.unplanned) == ["DELETE /v1/auth/login", "GET /v1/users/extra"]


@pytest.mark.parametrize(
    "path", ["/healthcare", "/health/deep", "/healthz", "/metrics", "/v10/widgets", "/v1"]
)
def test_served_operation_outside_the_contract_and_the_root_allowlist_fails(path: str) -> None:
    served = served_schema(widget_model=None)
    served["paths"][path] = {"get": {"responses": {"200": {"description": "ok"}}}}

    report = contract_check.check_contract(contract_schema(), served)

    assert _described(report.plan.unplanned) == [f"GET {path}"]
    assert not report.passed


def test_other_method_on_a_root_path_is_not_skipped() -> None:
    served = served_schema(widget_model=None)
    served["paths"]["/health"]["post"] = {"responses": {"200": {"description": "ok"}}}

    plan = plan_comparison(contract_schema(), served)

    assert _described(plan.skipped) == ["GET /health", "GET /health/ready"]
    assert _described(plan.unplanned) == ["POST /health"]


def test_path_template_ignores_parameter_names() -> None:
    assert path_template("/v1/widgets/{widget_id}/parts/{part_id}") == "/v1/widgets/{}/parts/{}"
    assert path_template("/v1/widgets/{id}") == path_template("/v1/widgets/{widget_id}")
    assert path_template("/v1/widgets") != path_template("/v1/widgets/{id}")


def test_operations_lists_only_http_methods() -> None:
    assert [operation.describe() for operation in operations(contract_schema())] == [
        "POST /v1/auth/login",
        "GET /v1/gadgets",
        "DELETE /v1/widgets/{widget_id}",
        "GET /v1/widgets/{widget_id}",
    ]
    assert operations({"openapi": "3.1.0"}) == []


def test_plan_compares_only_implemented_operations_present_in_the_contract() -> None:
    plan = plan_comparison(
        contract_schema(), served_schema(with_template_routes=True), SYNTHETIC_TEMPLATE_SKIPS
    )

    assert _described(plan.compared) == ["GET /v1/widgets/{widget_id}"]
    assert _described(plan.skipped) == [
        "GET /health",
        "GET /health/ready",
        "POST /v1/auth/login",
        "GET /v1/users",
    ]
    assert plan.unplanned == ()
    assert list(plan.base["paths"]) == ["/v1/widgets/{widget_id}"]
    assert set(plan.base["paths"]["/v1/widgets/{widget_id}"]) == {"parameters", "get"}
    assert list(plan.revision["paths"]) == ["/v1/widgets/{widget_id}"]


def test_plan_pairs_operations_whose_path_parameters_are_named_differently() -> None:
    plan = plan_comparison(contract_schema(), served_schema(with_renamed_path_parameter=True))

    assert _described(plan.compared) == ["GET /v1/widgets/{id}"]
    assert plan.unplanned == ()
    assert list(plan.base["paths"]) == ["/v1/widgets/{widget_id}"]
    assert list(plan.revision["paths"]) == ["/v1/widgets/{id}"]


def test_plan_reports_an_implemented_operation_the_contract_lacks() -> None:
    plan = plan_comparison(contract_schema(), served_schema(with_unknown_route=True))

    assert _described(plan.unplanned) == ["POST /v1/unknown"]
    assert _described(plan.compared) == ["GET /v1/widgets/{widget_id}"]


def test_plan_reports_a_method_the_contract_lacks_on_a_known_path() -> None:
    served = served_schema()
    served["paths"]["/v1/widgets/{widget_id}"]["patch"] = {
        "responses": {"204": {"description": "ok"}}
    }

    plan = plan_comparison(contract_schema(), served)

    assert _described(plan.unplanned) == ["PATCH /v1/widgets/{widget_id}"]


def test_plan_with_no_skipped_operations_compares_template_paths() -> None:
    plan = plan_comparison(contract_schema(), served_schema(with_template_routes=True), ())

    assert _described(plan.compared) == ["POST /v1/auth/login", "GET /v1/widgets/{widget_id}"]
    assert _described(plan.unplanned) == ["GET /health", "GET /health/ready", "GET /v1/users"]


def test_prune_keeps_only_components_reachable_from_kept_operations() -> None:
    contract = contract_schema()

    pruned = prune(contract, [Operation("/v1/widgets/{widget_id}", "get")])

    assert pruned["components"] == {
        "parameters": {"WidgetId": contract["components"]["parameters"]["WidgetId"]},
        "schemas": {
            "Maker": contract["components"]["schemas"]["Maker"],
            "Widget": contract["components"]["schemas"]["Widget"],
        },
    }
    assert "servers" not in pruned
    assert "tags" not in pruned
    assert pruned["info"] == contract["info"]


def test_prune_keeps_security_schemes_used_by_kept_operations() -> None:
    pruned = prune(contract_schema(), [Operation("/v1/widgets/{widget_id}", "delete")])

    assert list(pruned["components"]["securitySchemes"]) == ["bearerAuth"]
    assert "schemas" not in pruned["components"]


def test_prune_does_not_share_state_with_the_source_schema() -> None:
    contract = contract_schema()

    pruned = prune(contract, [Operation("/v1/widgets/{widget_id}", "get")])
    pruned["paths"]["/v1/widgets/{widget_id}"]["get"]["responses"].clear()
    pruned["components"]["schemas"]["Widget"]["required"].clear()

    assert contract == contract_schema()


def test_prune_rejects_an_unresolved_reference() -> None:
    contract = contract_schema()
    del contract["components"]["schemas"]["Maker"]

    with pytest.raises(ContractToolError, match="#/components/schemas/Maker"):
        prune(contract, [Operation("/v1/widgets/{widget_id}", "get")])


def test_check_without_compared_operations_passes_without_running_oasdiff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_if_called(*arguments: Any) -> OasdiffResult:
        raise AssertionError("oasdiff must not run when nothing is compared")

    monkeypatch.setattr(contract_check, "run_oasdiff", fail_if_called)

    report = contract_check.check_contract(
        contract_schema(),
        served_schema(widget_model=None, with_template_routes=True),
        SYNTHETIC_TEMPLATE_SKIPS,
    )

    assert report.passed
    assert report.breaking is None
    assert render_report(report).splitlines() == [
        "Contract check: compared 0, skipped 4, missing from the contract 0.",
        "  skipped: GET /health",
        "  skipped: GET /health/ready",
        "  skipped: POST /v1/auth/login",
        "  skipped: GET /v1/users",
        "Contract check passed.",
    ]


def test_check_fails_on_an_unplanned_operation_without_compared_operations() -> None:
    report = contract_check.check_contract(
        contract_schema(),
        served_schema(widget_model=None, with_unknown_route=True),
    )

    assert not report.passed
    assert "  POST /v1/unknown" in render_report(report).splitlines()
    assert render_report(report).splitlines()[-1] == "Contract check failed."


def test_report_fails_and_prints_the_oasdiff_finding_on_a_breaking_difference() -> None:
    plan = plan_comparison(contract_schema(), served_schema())
    finding = "error [synthetic-rule] in API GET /v1/widgets/{widget_id}"

    report = CheckReport(plan=plan, breaking=OasdiffResult(exit_code=1, output=f"{finding}\n"))

    assert not report.passed
    assert finding in render_report(report).splitlines()
    assert CheckReport(plan=plan, breaking=OasdiffResult(exit_code=0, output="")).passed


def test_missing_contract_copy_points_to_contract_sync(tmp_path: Path) -> None:
    with pytest.raises(ContractToolError, match="Run 'make contract-sync'"):
        load_contract(tmp_path / "openapi.yaml")


def test_contract_copy_that_is_not_an_openapi_document_is_rejected(tmp_path: Path) -> None:
    contract_path = tmp_path / "openapi.yaml"
    contract_path.write_text("- synthetic\n", encoding="utf-8")

    with pytest.raises(ContractToolError, match="not an OpenAPI document"):
        load_contract(contract_path)


def test_unreadable_contract_copy_is_rejected(tmp_path: Path) -> None:
    contract_path = tmp_path / "openapi.yaml"
    contract_path.write_text("paths: [unclosed\n", encoding="utf-8")

    with pytest.raises(ContractToolError, match="not readable as YAML"):
        load_contract(contract_path)


def test_main_reports_a_missing_contract_copy_with_exit_code_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(contract_check, "CONTRACT_PATH", tmp_path / "openapi.yaml")
    monkeypatch.delenv("CONTRACTS_DIR", raising=False)

    assert contract_check.main(["check"]) == 2
    assert contract_check.main(["diff"]) == 2
    assert capsys.readouterr().err.count("Run 'make contract-sync'") == 2


def _patch_loaders(monkeypatch: pytest.MonkeyPatch, served: dict[str, Any]) -> None:
    monkeypatch.delenv("CONTRACTS_DIR", raising=False)
    monkeypatch.setattr(contract_check, "load_contract", contract_schema)
    monkeypatch.setattr(contract_check, "require_contract_copy", contract_schema)
    monkeypatch.setattr(contract_check, "served_schema", lambda: served)
    # The synthetic contract has no WebSocket operation; the chat socket is covered below.
    monkeypatch.setattr(contract_check, "served_websocket_paths", lambda: None)


def test_main_check_returns_0_on_a_passing_report(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _patch_loaders(monkeypatch, served_schema())
    monkeypatch.setattr(
        contract_check, "run_oasdiff", lambda *arguments: OasdiffResult(exit_code=0, output="")
    )

    assert contract_check.main(["check"]) == 0
    output = capsys.readouterr().out
    assert "Contract copy freshness not verified" in output
    assert "  compared: GET /v1/widgets/{widget_id}" in output.splitlines()
    assert output.splitlines()[-1] == "Contract check passed."


def test_main_check_returns_1_on_a_breaking_difference(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _patch_loaders(monkeypatch, served_schema(widget_model=WidgetWithoutName))
    monkeypatch.setattr(
        contract_check,
        "run_oasdiff",
        lambda *arguments: OasdiffResult(exit_code=1, output="error [synthetic-rule]\n"),
    )

    assert contract_check.main(["check"]) == 1
    assert "error [synthetic-rule]" in capsys.readouterr().out


def test_main_check_returns_1_on_an_unplanned_operation(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _patch_loaders(monkeypatch, served_schema(widget_model=None, with_unknown_route=True))

    assert contract_check.main(["check"]) == 1
    assert "  POST /v1/unknown" in capsys.readouterr().out.splitlines()


def test_main_diff_returns_0_when_differences_exist(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _patch_loaders(monkeypatch, served_schema(with_unknown_route=True))
    monkeypatch.setattr(
        contract_check,
        "run_oasdiff",
        lambda *arguments: OasdiffResult(exit_code=0, output="error [synthetic-rule]\n"),
    )

    assert contract_check.main(["diff"]) == 0
    assert capsys.readouterr().out == "error [synthetic-rule]\n"


def test_main_returns_2_on_an_unexpected_error(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _patch_loaders(monkeypatch, served_schema())

    def crash(*arguments: Any) -> OasdiffResult:
        raise RuntimeError("synthetic crash")

    monkeypatch.setattr(contract_check, "run_oasdiff", crash)

    assert contract_check.main(["check"]) == 2
    assert contract_check.main(["diff"]) == 2
    assert "synthetic crash" in capsys.readouterr().err


def test_main_check_returns_2_on_a_stale_contract_copy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    contracts_dir = _contracts_folder(tmp_path)
    copy_dir = tmp_path / "copy"
    sync_contract(contracts_dir, copy_dir)
    (contracts_dir / "openapi.yaml").write_text(CONTRACT_SOURCE + "tags: []\n", encoding="utf-8")
    monkeypatch.setattr(contract_check, "CONTRACT_PATH", copy_dir / "openapi.yaml")
    monkeypatch.setenv("CONTRACTS_DIR", str(contracts_dir))

    assert contract_check.main(["check"]) == 2
    assert "Run 'make contract-sync'" in capsys.readouterr().err


def test_fresh_contract_copy_is_confirmed(tmp_path: Path) -> None:
    contracts_dir = _contracts_folder(tmp_path)
    copy_dir = tmp_path / "copy"
    sync_contract(contracts_dir, copy_dir)

    assert verify_contract_copy(contracts_dir, copy_dir) == (
        f"Contract copy matches the contracts folder {contracts_dir}."
    )


@pytest.mark.parametrize(
    ("changed_source", "stale_file"),
    [
        ("openapi.yaml", "openapi.yaml"),
        ("data-model/_errors.md", "error-registry.json"),
    ],
)
def test_stale_contract_copy_points_to_contract_sync(
    tmp_path: Path,
    changed_source: str,
    stale_file: str,
) -> None:
    contracts_dir = _contracts_folder(tmp_path)
    copy_dir = tmp_path / "copy"
    sync_contract(contracts_dir, copy_dir)
    changed = {
        "openapi.yaml": CONTRACT_SOURCE + "tags: []\n",
        "data-model/_errors.md": ERRORS_SOURCE.replace("404", "410"),
    }
    (contracts_dir / changed_source).write_text(changed[changed_source], encoding="utf-8")

    with pytest.raises(ContractToolError, match="Run 'make contract-sync'") as raised:
        verify_contract_copy(contracts_dir, copy_dir)

    assert str(raised.value).startswith(f"{stale_file} in ")


def test_missing_copied_file_counts_as_stale(tmp_path: Path) -> None:
    contracts_dir = _contracts_folder(tmp_path)
    copy_dir = tmp_path / "copy"
    sync_contract(contracts_dir, copy_dir)
    (copy_dir / "error-registry.json").unlink()

    with pytest.raises(ContractToolError, match="error-registry.json in "):
        verify_contract_copy(contracts_dir, copy_dir)


@pytest.mark.parametrize("contracts_dir", [None, Path("/synthetic/missing/contracts")])
def test_unreachable_contracts_folder_is_reported_and_does_not_fail_in_ci(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    contracts_dir: Path | None,
) -> None:
    monkeypatch.setenv("CI", "true")

    message = verify_contract_copy(contracts_dir, tmp_path)

    assert message.startswith("Contract copy freshness not verified")
    assert "not reachable" in message


@pytest.mark.parametrize("contracts_dir", [None, Path("/synthetic/missing/contracts")])
def test_unreachable_contracts_folder_outside_ci_asks_for_contracts_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    contracts_dir: Path | None,
) -> None:
    monkeypatch.delenv("CI", raising=False)

    with pytest.raises(ContractToolError, match="Set CONTRACTS_DIR"):
        verify_contract_copy(contracts_dir, tmp_path)


def test_main_check_returns_2_outside_ci_when_the_contracts_folder_is_unreachable(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("CONTRACTS_DIR", raising=False)

    assert contract_check.main(["check"]) == 2
    assert "Set CONTRACTS_DIR" in capsys.readouterr().err


def test_invalid_contracts_folder_source_is_a_tool_error(tmp_path: Path) -> None:
    contracts_dir = _contracts_folder(tmp_path)
    (contracts_dir / "openapi.yaml").write_text("- synthetic\n", encoding="utf-8")

    with pytest.raises(ContractToolError, match="cannot verify the contract copy"):
        verify_contract_copy(contracts_dir, tmp_path)


def test_main_rejects_an_unknown_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert contract_check.main([]) == 2
    assert contract_check.main(["verify"]) == 2
    assert "Usage:" in capsys.readouterr().err


def test_docker_that_cannot_start_is_a_tool_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing_docker(*arguments: Any, **options: Any) -> None:
        raise FileNotFoundError("docker")

    monkeypatch.setattr(contract_check.subprocess, "run", missing_docker)

    with pytest.raises(ContractToolError, match="cannot start Docker"):
        contract_check.run_oasdiff(("changelog",), contract_schema(), served_schema())


def test_oasdiff_that_does_not_finish_is_a_tool_error(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[list[str]] = []

    def hang(command: list[str], **options: Any) -> None:
        commands.append(command)
        raise contract_check.subprocess.TimeoutExpired(command, options["timeout"])

    monkeypatch.setattr(contract_check.subprocess, "run", hang)

    with pytest.raises(ContractToolError, match="did not finish"):
        contract_check.run_oasdiff(("changelog",), contract_schema(), served_schema())

    assert commands[0][:2] == ["docker", "run"]
    assert commands[1][:3] == ["docker", "rm", "--force"]
    assert commands[1][3] == commands[0][commands[0].index("--name") + 1]


def test_schema_files_are_readable_by_the_container_user(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    modes: dict[str, int] = {}
    contract_copy = tmp_path / "openapi.yaml"
    contract_copy.write_text(CONTRACT_SOURCE, encoding="utf-8")
    contract_copy.chmod(0o600)

    def record_modes(command: list[str], **options: Any) -> Any:
        workspace = Path(command[command.index("--volume") + 1].split(":")[0])
        modes[workspace.name] = workspace.stat().st_mode & 0o777
        for schema_file in workspace.iterdir():
            modes[schema_file.name] = schema_file.stat().st_mode & 0o777
        return contract_check.subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(contract_check.subprocess, "run", record_modes)
    previous_umask = contract_check.os.umask(0o077)
    try:
        contract_check.run_oasdiff(("changelog",), contract_copy, served_schema())
    finally:
        contract_check.os.umask(previous_umask)

    assert sorted(modes.values()) == [0o644, 0o644, 0o755]


WEBSOCKET_CONTRACT: dict[str, Any] = {
    "openapi": "3.1.0",
    "paths": {"/v1/chats/ws": {"get": {"operationId": "chats_connect_socket"}}},
}


def test_websocket_operations_hold_only_the_chat_socket() -> None:
    assert WEBSOCKET_OPERATIONS == (("GET", "/v1/chats/ws"),)
    assert ("GET", "/v1/chats/ws") not in SKIPPED_OPERATIONS


def test_a_served_websocket_route_is_compared_with_the_contract_get() -> None:
    plan = plan_websockets(WEBSOCKET_CONTRACT, ["/v1/chats/ws"])

    assert plan.passed
    assert _described(plan.compared) == ["GET /v1/chats/ws"]


def test_a_websocket_route_the_contract_lacks_fails() -> None:
    plan = plan_websockets(WEBSOCKET_CONTRACT, ["/v1/chats/ws", "/v1/other/ws"])

    assert not plan.passed
    assert _described(plan.unplanned) == ["GET /v1/other/ws"]


def test_a_websocket_route_missing_from_the_declared_list_fails() -> None:
    plan = plan_websockets(WEBSOCKET_CONTRACT, ["/v1/chats/ws"], declared=())

    assert not plan.passed
    assert _described(plan.undeclared) == ["GET /v1/chats/ws"]


def test_a_declared_websocket_route_the_application_does_not_serve_fails() -> None:
    plan = plan_websockets(WEBSOCKET_CONTRACT, [])

    assert not plan.passed
    assert _described(plan.not_served) == ["GET /v1/chats/ws"]


def test_the_report_lists_the_websocket_comparison_and_fails_on_a_gap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(contract_check, "run_oasdiff", lambda *arguments: None)

    report = contract_check.check_contract(
        WEBSOCKET_CONTRACT, {"openapi": "3.1.0", "paths": {}}, (), websocket_paths=[]
    )

    assert not report.passed
    assert (
        "WEBSOCKET_OPERATIONS entries the application does not serve:"
        in render_report(report).splitlines()
    )


def test_the_application_serves_exactly_the_declared_websocket_routes() -> None:
    assert contract_check.served_websocket_paths() == ["/v1/chats/ws"]
