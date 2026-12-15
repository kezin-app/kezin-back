import copy
from typing import Any
from uuid import uuid4

import pytest

from app.modules.places.api.schemas import AdminPlaceUpdateRequest, AdminPlaceUpsertRequest
from app.modules.places.application.mappers.place_draft_mapper import place_draft
from app.modules.places.domain.rules.place_validation import validate_hours, validate_kind_fields
from tool.local.seed_places import load_places, place_body, texts_body, texts_differ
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
        ("nature", {"short_description": {"ru": "Только", "en": "Only two"}}, "short_description"),
        (
            "nature",
            {"short_description": {"ru": "Здесь безопасно", "kk": "Сипаттама", "en": "Text"}},
            "forbidden word",
        ),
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


def test_the_create_body_carries_the_three_languages(places: list[dict[str, Any]]) -> None:
    place = _place(places, "nature")
    category_ids = {slug: str(uuid4()) for slug in load_category_slugs()}

    body = place_body(place, str(uuid4()), category_ids)

    assert set(body["short_description"]) == {"ru", "kk", "en"}
    assert all(body["short_description"].values())
    assert body["opening_hours"] is None
    assert body["confirm_checked"] is True


def _stored(place: dict[str, Any]) -> dict[str, Any]:
    """The admin response of a seed place that was loaded with Russian texts only and then
    edited in the admin: a photo, a tip and its own hours."""
    access = place["access"]
    media_id = str(uuid4())
    return {
        "city": {"id": str(uuid4()), "name": "Алматы"},
        "district": {"id": str(uuid4()), "name": "Район"},
        "kind": place["kind"],
        "subtype": place["subtype"],
        "names": place["names"],
        "short_description": {"ru": place["short_description"]["ru"], "kk": None, "en": None},
        "description": None,
        "how_to_get": None,
        "tips": {"ru": "Совет", "kk": None, "en": None},
        "address": "Изменённый адрес",
        "point": {"lat": 43.2, "lng": 76.9},
        "opening_hours": None,
        "hours_exceptions": [],
        "access": None
        if access is None
        else {
            "season_text": None,
            "season_start": "05-01",
            "season_end": "10-15",
            "entry_text": None,
            "pass_required": access["pass_required"],
        },
        "photos": [
            {
                "image": {"media_id": media_id, "url": "https://media.test/a.jpg"},
                "alt_text": {"ru": "Фото", "kk": None, "en": None},
            }
        ],
        "categories": [{"id": str(uuid4()), "name": "Категория"}],
        "updated_at": "2026-12-01T10:00:00.123456Z",
    }


def test_a_text_update_keeps_the_stored_fields_and_takes_the_seed_texts(
    places: list[dict[str, Any]],
) -> None:
    place = next(item for item in places if item["slug"] == "kok-zhailau")
    stored = _stored(place)

    body = texts_body(place, stored)

    assert texts_differ(body, stored)
    assert body["short_description"] == place["short_description"]
    assert body["how_to_get"] == place["how_to_get"]
    assert body["access"]["entry_text"] == place["access"]["entry_text"]
    assert body["access"]["season_start"] == "05-01"
    assert body["address"] == "Изменённый адрес"
    assert body["tips"] == stored["tips"]
    assert body["photos"] == [
        {
            "media_id": stored["photos"][0]["image"]["media_id"],
            "alt_text": {"ru": "Фото", "kk": None, "en": None},
        }
    ]
    assert body["category_ids"] == [stored["categories"][0]["id"]]
    assert body["confirm_checked"] is False
    assert body["expected_updated_at"] == stored["updated_at"]
    AdminPlaceUpdateRequest.model_validate(body)


def test_a_place_whose_texts_match_the_seed_is_not_updated(places: list[dict[str, Any]]) -> None:
    place = next(item for item in places if item["slug"] == "kok-zhailau")
    stored = _stored(place)
    stored.update(
        short_description=place["short_description"],
        how_to_get=place["how_to_get"],
        access={**stored["access"], "entry_text": place["access"]["entry_text"]},
    )

    assert not texts_differ(texts_body(place, stored), stored)
