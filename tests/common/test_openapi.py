import json
from typing import Any

from app.main import create_app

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
