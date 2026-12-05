"""The funnel and counters responses carry days, counter dimensions and counts only: no field
identifies a user, a device, an install or an address (BRQ-14 R10, AC10; BRQ-13 R14;
analytics.admin.yaml `AdminAnalyticsFunnelResponse`, `AdminAnalyticsCounter`)."""

import pytest
from pydantic import BaseModel

from app.modules.analytics.api.schemas import (
    AdminAnalyticsCounterPageResponse,
    AdminAnalyticsFunnelResponse,
)
from tests.analytics.api.test_schemas import _IDENTIFIER_WORDS, _field_paths

# `name` is the closed counter-name enum and `category_id` a catalog reference, as the contract
# lists them; neither names a person.
_ALLOWED = {"items.name", "items.category_id"}
_EXPECTED_FIELDS = {
    AdminAnalyticsFunnelResponse: {
        "from",
        "to",
        "totals",
        "totals.view",
        "totals.join",
        "totals.confirm",
        "totals.attend",
        "days",
        "days.day",
        "days.steps",
        "days.steps.view",
        "days.steps.join",
        "days.steps.confirm",
        "days.steps.attend",
    },
    AdminAnalyticsCounterPageResponse: {
        "items",
        "items.day",
        "items.name",
        "items.platform",
        "items.app_version",
        "items.screen",
        "items.category_id",
        "items.event_type",
        "items.count",
    },
}


@pytest.mark.parametrize("model", list(_EXPECTED_FIELDS))
def test_no_response_field_identifies_anyone(model: type[BaseModel]) -> None:
    schema = model.model_json_schema(by_alias=True)
    paths = _field_paths(schema, schema.get("$defs", {}), "")

    offenders = [
        path
        for path in paths
        if path not in _ALLOWED and _IDENTIFIER_WORDS & set(path.rsplit(".", 1)[-1].split("_"))
    ]

    assert offenders == []
    assert {path for path in paths if not path.startswith("pagination")} == _EXPECTED_FIELDS[model]
