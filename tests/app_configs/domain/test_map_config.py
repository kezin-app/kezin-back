import pytest

from app.modules.app_configs.domain.exceptions import AttributionRequiredError, TileUrlInvalidError
from app.modules.app_configs.domain.rules.map_config import (
    check_attribution_text,
    check_tile_url_template,
)


@pytest.mark.parametrize(
    "template",
    [
        "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        "https://api.maptiler.com/maps/streets/{z}/{x}/{y}.png?key=pk123",
        "https://{s}.tile.example.org/{z}/{x}/{y}{r}.png",
        "https://tiles.example.org/{y}/{x}/{z}",
    ],
)
def test_an_https_template_with_the_three_placeholders_is_accepted(template: str) -> None:
    check_tile_url_template(template)


@pytest.mark.parametrize(
    "template",
    [
        "https://tile.example.org/{z}/{x}.png",
        "https://tile.example.org/{z}/{y}.png",
        "https://tile.example.org/{x}/{y}.png",
        "http://tile.example.org/{z}/{x}/{y}.png",
        "ftp://tile.example.org/{z}/{x}/{y}.png",
        "tile.example.org/{z}/{x}/{y}.png",
        "https:///{z}/{x}/{y}.png",
        "https://tile.example.org/{z}/{x}/{y}.png ",
        "https://[tile.example.org/{z}/{x}/{y}.png",
        "https://t.example.org/{z}/{x}/{y}.png?u={user_id}",
        "https://t.example.org/{z}/{x}/{y}.png?u={USER}",
        "https://t.example.org/{z}/{x}/{y}.png?u={uid}",
        "https://t.example.org/{z}/{x}/{y}.png?d={Device_Id}",
        "https://t.example.org/{z}/{x}/{y}.png?s={session}",
        "https://t.example.org/{z}/{x}/{y}.png?p={phone}",
        "https://t.example.org/{z}/{x}/{y}.png?e={EMAIL}",
        "https://user@tile.example.org/{z}/{x}/{y}.png",
        "https://user:password@tile.example.org/{z}/{x}/{y}.png",
        "https://@tile.example.org/{z}/{x}/{y}.png",
        "",
    ],
)
def test_a_template_breaking_the_rule_is_refused(template: str) -> None:
    with pytest.raises(TileUrlInvalidError) as raised:
        check_tile_url_template(template)

    assert raised.value.code == "APP_CONFIG_TILE_URL_INVALID"
    assert raised.value.details["field_errors"] == [
        {"field_name": "tile_url_template", "message": "app_config_tile_url_invalid"}
    ]


@pytest.mark.parametrize(
    "text",
    [
        "© OpenStreetMap contributors",
        "© MapTiler © OpenStreetMap contributors",
        "©\u00a0OpenStreetMap\u00a0contributors",
        "©  OpenStreetMap \u2009 contributors",
        "&copy; OpenStreetMap contributors",
        "(c) OpenStreetMap contributors",
        "(C) OpenStreetMap contributors",
    ],
)
def test_an_attribution_with_the_osm_credit_is_accepted(text: str) -> None:
    check_attribution_text(text)


@pytest.mark.parametrize(
    "text",
    [
        "© MapTiler",
        "OpenStreetMap contributors",
        "© openstreetmap contributors",
        "&copy OpenStreetMap contributors",
        "(c)OpenStreetMapcontributors",
        "",
    ],
)
def test_an_attribution_without_the_osm_credit_is_refused(text: str) -> None:
    with pytest.raises(AttributionRequiredError) as raised:
        check_attribution_text(text)

    assert raised.value.code == "APP_CONFIG_ATTRIBUTION_REQUIRED"
    assert raised.value.details["field_errors"] == [
        {"field_name": "attribution_text", "message": "app_config_attribution_required"}
    ]
