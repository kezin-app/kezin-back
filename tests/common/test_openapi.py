import copy
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.middleware import _normalize_nullable
from app.main import create_app
from tests.error_contract import (
    CONTRACT_ERROR_DETAILS_FIELDS,
    CONTRACT_ERROR_DETAILS_REQUIRED_FIELDS,
    CONTRACT_ERROR_RESPONSE_FIELDS,
    CONTRACT_FIELD_ERROR_FIELDS,
)

_HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


def _operations(schema: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        operation
        for path_item in schema["paths"].values()
        for method, operation in path_item.items()
        if method in _HTTP_METHODS
    ]


def _parameter_names(schema: dict[str, Any], operation: dict[str, Any]) -> set[str]:
    names = set()
    for parameter in operation.get("parameters", []):
        if "$ref" in parameter:
            parameter = schema["components"]["parameters"][parameter["$ref"].rsplit("/", 1)[-1]]
        names.add(parameter["name"])
    return names


def test_validation_responses_reference_the_shared_error_response() -> None:
    schema = create_app().openapi()
    validation_responses = [
        operation["responses"]["422"]
        for operation in _operations(schema)
        if "422" in operation["responses"]
    ]

    assert "HTTPValidationError" not in json.dumps(schema)
    assert validation_responses
    for response in validation_responses:
        assert response["description"] == "Validation failed"
        assert response["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ErrorResponse"
        }


def test_every_operation_carries_the_accept_language_parameter() -> None:
    schema = create_app().openapi()
    operations = _operations(schema)

    assert operations
    for operation in operations:
        assert "Accept-Language" in _parameter_names(schema, operation)


def test_accept_language_parameter_declares_the_russian_fallback() -> None:
    parameter = create_app().openapi()["components"]["parameters"]["AcceptLanguage"]

    assert parameter["schema"]["default"] == "ru"
    assert parameter["required"] is False


def test_every_api_path_is_served_under_v1_except_health() -> None:
    paths = sorted(create_app().openapi()["paths"])

    assert [path for path in paths if not path.startswith("/v1/")] == ["/health", "/health/ready"]
    assert any(path.startswith("/v1/auth/") for path in paths)
    assert any(path.startswith("/v1/users") for path in paths)


def test_error_schemas_are_closed_to_the_contract_fields() -> None:
    schemas = create_app().openapi()["components"]["schemas"]
    error_response = schemas["ErrorResponse"]
    error_details = schemas["ErrorDetails"]
    field_error = schemas["FieldError"]

    assert error_response["additionalProperties"] is False
    assert set(error_response["properties"]) == CONTRACT_ERROR_RESPONSE_FIELDS
    assert set(error_response["required"]) == CONTRACT_ERROR_RESPONSE_FIELDS
    assert error_details["additionalProperties"] is False
    assert set(error_details["properties"]) == CONTRACT_ERROR_DETAILS_FIELDS
    assert set(error_details["required"]) == CONTRACT_ERROR_DETAILS_REQUIRED_FIELDS
    assert error_details["properties"]["error_code"]["pattern"] == "^[A-Z][A-Z0-9_]*$"
    assert field_error["additionalProperties"] is False
    assert set(field_error["properties"]) == CONTRACT_FIELD_ERROR_FIELDS
    assert schemas["ErrorPresentation"]["enum"] == [
        "snackbar",
        "banner",
        "inline",
        "alert",
        "full_screen",
        "silent",
    ]
    assert error_details["properties"]["offer"]["enum"] == [
        "join_waitlist",
        "sign_in_with_provider",
        "open_settings",
        "update_app",
        None,
    ]


@pytest.mark.parametrize(
    "path",
    ["/health", "/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"],
)
def test_system_paths_are_served_at_the_root_and_not_under_v1(path: str) -> None:
    client = TestClient(create_app())

    assert client.get(path).status_code == 200
    assert client.get(f"/v1{path}").status_code == 404


# --- nullable rewrite (`_normalize_nullable`) -------------------------------------------------


def test_nullable_scalar_becomes_a_type_list_with_its_keywords() -> None:
    node = {
        "anyOf": [{"type": "string", "maxLength": 128}, {"type": "null"}],
        "description": "label",
    }

    _normalize_nullable(node)

    assert node == {"type": ["string", "null"], "maxLength": 128, "description": "label"}


def test_nullable_enum_gains_null() -> None:
    node = {"anyOf": [{"type": "string", "enum": ["a", "b"]}, {"type": "null"}]}

    _normalize_nullable(node)

    assert node == {"type": ["string", "null"], "enum": ["a", "b", None]}


def test_nullable_const_becomes_an_enum_that_accepts_null() -> None:
    node = {"anyOf": [{"type": "string", "const": "bearer"}, {"type": "null"}]}

    _normalize_nullable(node)

    assert node == {"type": ["string", "null"], "enum": ["bearer", None]}


def test_nullable_reference_becomes_one_of() -> None:
    node = {"anyOf": [{"$ref": "#/components/schemas/X"}, {"type": "null"}], "default": None}

    _normalize_nullable(node)

    assert node == {
        "oneOf": [{"$ref": "#/components/schemas/X"}, {"type": "null"}],
        "default": None,
    }


def test_nested_nullable_schemas_are_rewritten() -> None:
    node = {"properties": {"a": {"anyOf": [{"type": "integer"}, {"type": "null"}]}}}

    _normalize_nullable(node)

    assert node == {"properties": {"a": {"type": ["integer", "null"]}}}


@pytest.mark.parametrize(
    "variants",
    [
        [{"type": "null"}, {"type": "null"}],
        [{"type": "string"}, {"type": "integer"}],
        [{"type": "string"}, {"type": "integer"}, {"type": "null"}],
        [{"type": ["string", "integer"]}, {"type": "null"}],
        [{"anyOf": [{"type": "string"}], "type": "string"}, {"type": "null"}],
        ["string", {"type": "null"}],
    ],
)
def test_other_any_of_shapes_are_left_unchanged(variants: list[Any]) -> None:
    node = {"anyOf": copy.deepcopy(variants)}

    _normalize_nullable(node)

    assert node == {"anyOf": variants}


# --- served schema pieces the contract check relies on ---------------------------------------

AUTH_SESSION_OPERATIONS = [
    ("/v1/auth/sign-out", "post"),
    ("/v1/auth/sessions", "get"),
    ("/v1/auth/sessions/{session_id}", "delete"),
]


def test_user_bearer_is_the_security_scheme_of_the_auth_session_operations() -> None:
    schema = create_app().openapi()

    scheme = schema["components"]["securitySchemes"]["UserBearer"]
    assert scheme["type"] == "http"
    assert scheme["scheme"] == "bearer"
    for path, method in AUTH_SESSION_OPERATIONS:
        assert schema["paths"][path][method]["security"] == [{"UserBearer": []}], path
    assert "security" not in schema["paths"]["/v1/auth/refresh"]["post"]


def test_nullable_fields_of_the_auth_schemas_are_written_as_in_the_contract() -> None:
    schemas = create_app().openapi()["components"]["schemas"]

    assert schemas["AuthRefreshResponse"]["properties"]["account_restriction"]["oneOf"] == [
        {"$ref": "#/components/schemas/AuthAccountRestriction"},
        {"type": "null"},
    ]
    device_label = schemas["AuthSessionItem"]["properties"]["device_label"]
    assert device_label["type"] == ["string", "null"]
    assert device_label["maxLength"] == 128
