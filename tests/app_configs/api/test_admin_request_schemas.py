"""Request-only rules of the app_configs admin bodies (validators that keep the published schema
unchanged); every failure is a pydantic `ValidationError`, answered as `VALIDATION_FAILED`."""

from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from app.common.localization.service import translate_in
from app.modules.app_configs.api.schemas import (
    AdminAppCalendarDayUpdateRequest,
    AdminAppMaintenanceUpdateRequest,
    AdminAppMapConfigUpdateRequest,
    AdminAppParameterUpdateRequest,
    AdminAppVersionUpdateRequest,
)
from app.modules.app_configs.domain.rules.maintenance_window import MAX_WINDOW

REASON = "Seasonal tuning"
VERSION_BODY: dict[str, Any] = {
    "latest_version": "1.2.0",
    "minimum_version": "1.0.0",
    "store_url": "https://apps.apple.com/app/id1",
}
MAP_BODY: dict[str, Any] = {
    "tile_url_template": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    "attribution_text": "© OpenStreetMap contributors",
    "attribution_url": "https://www.openstreetmap.org/copyright",
    "min_zoom": 1,
    "max_zoom": 19,
    "default_center": {"lat": 43.2, "lng": 76.9},
}
PARAMETER_BODY: dict[str, Any] = {"bool_value": None, "int_value": 7, "reason": REASON}
CALENDAR_BODY: dict[str, Any] = {"is_working_day": False, "note": "Transfer"}
MAINTENANCE_BODY: dict[str, Any] = {
    "starts_at": "2031-01-01T00:00:00+05:00",
    "ends_at": "2031-01-01T02:00:00+05:00",
    "reason": REASON,
}


def _refused(model: type[BaseModel], body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(body)


def test_an_integral_number_is_accepted_as_an_int() -> None:
    request = AdminAppParameterUpdateRequest.model_validate({**PARAMETER_BODY, "int_value": 7.0})

    assert request.int_value == 7
    assert type(request.int_value) is int


@pytest.mark.parametrize("value", [7.5, True, "7", float("inf"), 2.0**31])
def test_a_non_integral_or_out_of_range_int_value_is_refused(value: Any) -> None:
    _refused(AdminAppParameterUpdateRequest, {**PARAMETER_BODY, "int_value": value})


@pytest.mark.parametrize(
    ("model", "body", "field"),
    [
        (AdminAppVersionUpdateRequest, VERSION_BODY, "store_url"),
        (AdminAppMapConfigUpdateRequest, MAP_BODY, "tile_url_template"),
        (AdminAppMapConfigUpdateRequest, MAP_BODY, "attribution_text"),
        (AdminAppMapConfigUpdateRequest, MAP_BODY, "attribution_url"),
        (AdminAppParameterUpdateRequest, PARAMETER_BODY, "reason"),
        (AdminAppCalendarDayUpdateRequest, CALENDAR_BODY, "note"),
        (AdminAppMaintenanceUpdateRequest, MAINTENANCE_BODY, "reason"),
    ],
)
def test_a_nul_character_is_refused(
    model: type[BaseModel], body: dict[str, Any], field: str
) -> None:
    model.model_validate(body)
    _refused(model, {**body, field: f"{body[field]}\x00"})


@pytest.mark.parametrize(
    "model", [AdminAppParameterUpdateRequest, AdminAppMaintenanceUpdateRequest]
)
def test_the_reason_is_stripped_and_checked_after_stripping(model: type[BaseModel]) -> None:
    body = PARAMETER_BODY if model is AdminAppParameterUpdateRequest else MAINTENANCE_BODY

    padded = model.model_validate({**body, "reason": f"  {REASON}\n"})
    longest = model.model_validate({**body, "reason": f" {'r' * 1000} "})

    assert padded.model_dump()["reason"] == REASON
    assert longest.model_dump()["reason"] == "r" * 1000
    _refused(model, {**body, "reason": "      "})
    _refused(model, {**body, "reason": "  abcd  "})
    _refused(model, {**body, "reason": "r" * 1001})


@pytest.mark.parametrize(
    ("note", "stored"), [("  Transfer ", "Transfer"), ("   ", None), ("", None)]
)
def test_the_note_is_stripped_and_a_blank_note_is_null(note: str, stored: str | None) -> None:
    request = AdminAppCalendarDayUpdateRequest.model_validate({**CALENDAR_BODY, "note": note})

    assert request.note == stored


@pytest.mark.parametrize(
    ("field", "value"),
    [("starts_at", "9999-12-31T23:00:00-05:00"), ("ends_at", "0001-01-01T01:00:00+05:00")],
)
def test_a_time_outside_the_utc_range_is_refused(field: str, value: str) -> None:
    _refused(AdminAppMaintenanceUpdateRequest, {**MAINTENANCE_BODY, field: value})


@pytest.mark.parametrize("locale", ["en", "kk", "ru"])
def test_the_window_invalid_text_names_the_maximum_window(locale: str) -> None:
    text = translate_in(locale, "app_config_maintenance_window_invalid")

    assert text != "app_config_maintenance_window_invalid"
    assert str(MAX_WINDOW.days) in text


@pytest.mark.parametrize("version", ["0.1.0", "0.0.0", "10.20.30", "1.0.100"])
def test_a_version_without_leading_zeros_is_accepted(version: str) -> None:
    AdminAppVersionUpdateRequest.model_validate(
        {**VERSION_BODY, "latest_version": version, "minimum_version": version}
    )


@pytest.mark.parametrize("version", ["01.0.0", "1.02.0", "1.0.00", "00.1.0"])
@pytest.mark.parametrize("field", ["latest_version", "minimum_version"])
def test_a_version_with_a_leading_zero_is_refused(field: str, version: str) -> None:
    _refused(AdminAppVersionUpdateRequest, {**VERSION_BODY, field: version})


@pytest.mark.parametrize("store_url", ["https://apps.apple.com/app/id1", None])
def test_an_https_store_url_or_null_is_accepted(store_url: str | None) -> None:
    request = AdminAppVersionUpdateRequest.model_validate({**VERSION_BODY, "store_url": store_url})

    assert request.store_url == store_url


@pytest.mark.parametrize(
    "store_url", ["http://apps.apple.com/app/id1", "https:///app", "ftp://x.test/a", "apps.test"]
)
def test_a_store_url_that_is_not_absolute_https_is_refused(store_url: str) -> None:
    _refused(AdminAppVersionUpdateRequest, {**VERSION_BODY, "store_url": store_url})


def test_the_attribution_url_keeps_http_and_https() -> None:
    for url in (
        "http://www.openstreetmap.org/copyright",
        "https://www.openstreetmap.org/copyright",
    ):
        AdminAppMapConfigUpdateRequest.model_validate({**MAP_BODY, "attribution_url": url})
