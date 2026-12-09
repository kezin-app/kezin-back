import copy
from typing import Any
from uuid import uuid4

import pytest

from app.modules.places.api.schemas import AdminPlaceUpsertRequest
from app.modules.places.application.mappers.place_draft_mapper import place_draft
from app.modules.places.domain.rules.place_validation import validate_hours, validate_kind_fields
from tool.local.seed_places import load_places, place_body
from tool.seed.validate_places_seed import load_category_slugs, main, validate


@pytest.fixture(scope="module")
def committed() -> list[dict[str, Any]]:
    return load_places()


@pytest.fixture
def places(committed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return copy.deepcopy(committed)


def _place(places: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    return next(place for place in places if place["kind"] == kind)


def test_the_committed_seed_is_valid(committed: list[dict[str, Any]]) -> None:
    assert validate(committed, load_category_slugs()) == []
    assert main([]) == 0


def test_the_committed_seed_covers_nature_and_venues(committed: list[dict[str, Any]]) -> None:
    subtypes = {place["subtype"] for place in committed}

    assert {"mountain", "trail", "lake", "park", "cafe", "sports_hall", "other"} <= subtypes
    assert sum(1 for place in committed if "learning" in place["categories"]) >= 4


def test_every_seed_place_is_accepted_by_the_admin_request(
    committed: list[dict[str, Any]],
) -> None:
    category_ids = {slug: str(uuid4()) for slug in load_category_slugs()}

    for place in committed:
        request = AdminPlaceUpsertRequest.model_validate(
            place_body(place, str(uuid4()), category_ids)
        )
        draft = place_draft(request.to_command(), None)
        validate_kind_fields(draft)
        validate_hours(draft)


@pytest.mark.parametrize(
    ("kind", "change", "expected"),
    [
        ("venue", {"opening_hours": None}, "seven weekdays"),
        ("venue", {"hours_source": None}, "hours_source"),
        ("venue", {"access": {}}, "a venue has no access"),
        ("nature", {"access": None}, "needs access"),
        ("nature", {"subtype": "cafe"}, "kind/subtype"),
        ("nature", {"lat": 51.1}, "outside the Almaty area"),
        ("nature", {"categories": ["unknown"]}, "categories"),
        ("nature", {"names": {"ru": "Имя", "en": "Name"}}, "names must have exactly"),
        ("nature", {"short_description": {"en": "Only English"}}, "short_description"),
        ("nature", {"short_description": {"ru": "Здесь безопасно"}}, "forbidden word"),
        ("nature", {"address": "a"}, "address"),
    ],
)
def test_a_broken_place_is_reported(
    places: list[dict[str, Any]], kind: str, change: dict[str, Any], expected: str
) -> None:
    _place(places, kind).update(change)

    problems = validate(places, load_category_slugs())

    assert len(problems) == 1
    assert expected in problems[0]


def test_overlapping_intervals_and_duplicates_are_reported(places: list[dict[str, Any]]) -> None:
    venue = _place(places, "venue")
    venue["opening_hours"]["monday"] = [
        {"opens": "09:00", "closes": "13:00"},
        {"opens": "12:00", "closes": "18:00"},
    ]
    places.append(copy.deepcopy(places[0]))

    problems = validate(places, load_category_slugs())

    assert any("intervals overlap" in problem for problem in problems)
    assert any("duplicate slug" in problem for problem in problems)


def test_a_seed_text_without_a_language_is_sent_as_null(places: list[dict[str, Any]]) -> None:
    place = _place(places, "nature")
    place["short_description"] = {"ru": "Описание"}
    category_ids = {slug: str(uuid4()) for slug in load_category_slugs()}

    body = place_body(place, str(uuid4()), category_ids)

    assert body["short_description"] == {"ru": "Описание", "kk": None, "en": None}
    assert body["opening_hours"] is None
    assert body["confirm_checked"] is True
