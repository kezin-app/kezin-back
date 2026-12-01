"""Check a served JSON body against a schema of the contract copy (docs/api/openapi.yaml).

A small validator for the keywords the contract's response schemas use: `$ref`, `type` (also
as a list), `enum`, `const`, `oneOf`, `required`, `properties`, `additionalProperties: false`,
`items`, `maxItems`, `minItems`, `maxLength`, `minLength`, `minimum`, `maximum`, `pattern` (searched, as JSON Schema
does) and the `uuid`, `date-time` (with an offset), `date`, `uri` (absolute) and `email` formats, plus
the annotations `description`, `title`, `default` and `example`. Any other keyword (`allOf`, `anyOf`, ...)
raises, so a schema it cannot check never passes silently.
"""

import re
from collections.abc import Mapping
from datetime import date, datetime
from functools import cache
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

from tool.contracts.contract_check import load_contract

_TYPES: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "null": (type(None),),
}


@cache
def _contract() -> dict[str, Any]:
    return load_contract()


_SUPPORTED_KEYWORDS = frozenset(
    {
        "$ref",
        "type",
        "enum",
        "const",
        "oneOf",
        "discriminator",
        "required",
        "properties",
        "additionalProperties",
        "items",
        "maxItems",
        "minItems",
        "maxLength",
        "minLength",
        "minimum",
        "maximum",
        "pattern",
        "format",
        "description",
        "title",
        "default",
        "example",
    }
)
_FORMATS = frozenset({"uuid", "date-time", "date", "uri", "email"})


class UnsupportedSchemaError(AssertionError):
    """The contract schema uses a keyword this validator does not check."""


def _require_supported(schema: Mapping[str, Any], path: str) -> None:
    unsupported = set(schema) - _SUPPORTED_KEYWORDS
    if unsupported:
        raise UnsupportedSchemaError(f"{path}: unsupported keywords {sorted(unsupported)}")
    if "format" in schema and schema["format"] not in _FORMATS:
        raise UnsupportedSchemaError(f"{path}: unsupported format {schema['format']!r}")
    additional = schema.get("additionalProperties", False)
    if additional is not False:
        raise UnsupportedSchemaError(f"{path}: additionalProperties {additional!r}")


def _date_time(text: str) -> datetime:
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if "T" not in text.upper() or parsed.tzinfo is None:
        raise ValueError("a date-time needs a time and a timezone offset")
    return parsed


def _absolute_uri(text: str) -> str:
    parsed = urlparse(text)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError("a uri needs a scheme and a host")
    return text


def _email(text: str) -> str:
    local, _, domain = text.partition("@")
    if not local or "." not in domain or " " in text:
        raise ValueError("an e-mail needs a local part and a dotted domain")
    return text


def _resolve(schema: Mapping[str, Any]) -> Mapping[str, Any]:
    while "$ref" in schema:
        name = str(schema["$ref"]).rsplit("/", 1)[-1]
        schema = _contract()["components"]["schemas"][name]
    return schema


def _type_matches(value: Any, type_name: str) -> bool:
    if type_name in ("integer", "number") and isinstance(value, bool):
        return False
    return isinstance(value, _TYPES[type_name])


def _errors(value: Any, schema: Mapping[str, Any], path: str) -> list[str]:
    schema = _resolve(schema)
    _require_supported(schema, path)
    if "oneOf" in schema:
        matching = [option for option in schema["oneOf"] if not _errors(value, option, path)]
        return [] if len(matching) == 1 else [f"{path}: matches {len(matching)} oneOf options"]
    errors: list[str] = []
    declared = schema.get("type")
    if declared is not None:
        names = declared if isinstance(declared, list) else [declared]
        if not any(_type_matches(value, name) for name in names):
            return [f"{path}: {value!r} is not of type {declared}"]
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: {value!r} != const {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, str):
        errors.extend(_string_errors(value, schema, path))
    if isinstance(value, int | float) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: {value!r} is below {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: {value!r} is above {schema['maximum']}")
    if isinstance(value, list):
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: more than {schema['maxItems']} items")
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: fewer than {schema['minItems']} items")
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            errors.extend(_errors(item, schema["items"], f"{path}[{index}]"))
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        missing = set(schema.get("required", ())) - set(value)
        if missing:
            errors.append(f"{path}: missing {sorted(missing)}")
        if schema.get("additionalProperties") is False:
            extra = set(value) - set(properties)
            if extra:
                errors.append(f"{path}: unexpected {sorted(extra)}")
        for name, item in value.items():
            if name in properties:
                errors.extend(_errors(item, properties[name], f"{path}.{name}"))
    return errors


def _string_errors(value: str, schema: Mapping[str, Any], path: str) -> list[str]:
    errors: list[str] = []
    if "maxLength" in schema and len(value) > schema["maxLength"]:
        errors.append(f"{path}: longer than {schema['maxLength']}")
    if "minLength" in schema and len(value) < schema["minLength"]:
        errors.append(f"{path}: shorter than {schema['minLength']}")
    if "pattern" in schema and re.search(schema["pattern"], value) is None:
        errors.append(f"{path}: {value!r} does not match {schema['pattern']!r}")
    parsers = {
        "uuid": UUID,
        "date-time": _date_time,
        "date": date.fromisoformat,
        "uri": _absolute_uri,
        "email": _email,
    }
    parser = parsers.get(str(schema.get("format")))
    if parser is not None:
        try:
            parser(value)
        except ValueError:
            errors.append(f"{path}: {value!r} is not a {schema['format']}")
    return errors


def assert_matches_contract_schema(body: Any, schema_name: str) -> None:
    """Assert that `body` is valid against the contract component `schema_name`."""
    errors = _errors(body, {"$ref": f"#/components/schemas/{schema_name}"}, schema_name)
    assert errors == [], errors
