"""The Metrics screen responses carry aggregates only: the event id is the only identifier
(BRQ-13 R14, AC19; analytics.admin.yaml `AdminAnalyticsEventMetric`)."""

from typing import Any

import pytest
from pydantic import BaseModel

from app.modules.analytics.api.schemas import (
    AdminAnalyticsEventMetricPageResponse,
    AdminAnalyticsWeeklyMetricPageResponse,
)

_IDENTIFIER_WORDS = frozenset(
    {
        "id",
        "user",
        "users",
        "organizer",
        "author",
        "person",
        "profile",
        "device",
        "install",
        "phone",
        "email",
        "ip",
        "name",
        "display",
        "avatar",
        "address",
        "lat",
        "lng",
        "title",
    }
)
# The event id is the only identifier (S8 step 3); the category is reference data (CatalogItem).
_ALLOWED = {"items.event_id", "items.category.id", "items.category.name"}


def _field_paths(schema: dict[str, Any], definitions: dict[str, Any], prefix: str) -> list[str]:
    if "$ref" in schema:
        return _field_paths(definitions[schema["$ref"].rsplit("/", 1)[-1]], definitions, prefix)
    for key in ("anyOf", "oneOf", "allOf"):
        if key in schema:
            return [
                path for part in schema[key] for path in _field_paths(part, definitions, prefix)
            ]
    if schema.get("type") == "array":
        return _field_paths(schema["items"], definitions, prefix)
    paths: list[str] = []
    for name, field in schema.get("properties", {}).items():
        path = f"{prefix}{name}"
        paths.append(path)
        paths.extend(_field_paths(field, definitions, f"{path}."))
    return paths


@pytest.mark.parametrize(
    "model", [AdminAnalyticsWeeklyMetricPageResponse, AdminAnalyticsEventMetricPageResponse]
)
def test_no_response_field_but_the_event_id_identifies_anything(model: type[BaseModel]) -> None:
    schema = model.model_json_schema()
    paths = _field_paths(schema, schema.get("$defs", {}), "")

    offenders = [
        path
        for path in paths
        if path not in _ALLOWED and _IDENTIFIER_WORDS & set(path.rsplit(".", 1)[-1].split("_"))
    ]

    assert "items.event_id" in paths or model is AdminAnalyticsWeeklyMetricPageResponse
    assert offenders == []
