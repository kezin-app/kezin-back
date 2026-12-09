"""Validate the Almaty places seed in seed/places/ (BRQ-04 4.7; places.md §2).

Usage (from backend/): python -m tool.seed.validate_places_seed [seed directory]

Offline and database-free: standard library only. Exits 1 and lists every problem found,
otherwise prints the counts. The rules repeat the admin request schema and the place validation
rules, so a valid file loads through `POST /v1/admin/places` unchanged.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any

SEED_DIR = Path(__file__).resolve().parents[2] / "seed" / "places"
CATEGORIES_FILE = SEED_DIR.parent / "catalogs" / "categories.json"
NAME_LANGUAGES = ("ru", "kk", "en")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
SUBTYPES = {
    "nature": ("mountain", "trail", "park", "lake", "other"),
    "venue": ("cafe", "anticafe", "sports_hall", "studio", "other"),
}
HOURS_SOURCES = ("osm", "estimate")
FORBIDDEN_WORDS = ("проверено", "безопасно", "checked", "verified", "safe")
# A little wider than the city bbox of seed/catalogs/city.json: the mountain places lie south of it.
MIN_LNG, MIN_LAT, MAX_LNG, MAX_LAT = 76.70, 43.00, 77.20, 43.42
NAME_MAX_LENGTH = 120
SHORT_DESCRIPTION_MAX_LENGTH = 300
ACCESS_TEXT_MAX_LENGTH = {"season_text": 200, "entry_text": 300}
HOW_TO_GET_MAX_LENGTH = 1000
ADDRESS_MIN_LENGTH, ADDRESS_MAX_LENGTH = 3, 300
SLUG_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
PLACE_KEYS = {
    "slug",
    "kind",
    "subtype",
    "names",
    "short_description",
    "address",
    "lat",
    "lng",
    "categories",
    "opening_hours",
    "hours_source",
    "access",
    "how_to_get",
}


def _text_problems(label: str, value: Any, max_length: int) -> list[str]:
    """A localized text: `ru` is required, `kk` and `en` are optional."""
    if not isinstance(value, dict) or not set(value) <= set(NAME_LANGUAGES) or "ru" not in value:
        return [f"{label}: must be an object with ru and optionally kk, en"]
    problems = []
    for language, text in value.items():
        if not isinstance(text, str) or not text.strip() or len(text) > max_length:
            problems.append(f"{label}.{language}: must be 1-{max_length} characters")
        elif any(word in text.lower() for word in FORBIDDEN_WORDS):
            problems.append(f"{label}.{language}: contains a forbidden word")
    return problems


def _minutes(value: str) -> int:
    return int(value[:2]) * 60 + int(value[3:])


def _day_problems(label: str, intervals: Any) -> list[str]:
    if not isinstance(intervals, list):
        return [f"{label}: must be a list of intervals"]
    spans = []
    for interval in intervals:
        if (
            not isinstance(interval, dict)
            or set(interval) != {"opens", "closes"}
            or not all(isinstance(v, str) and TIME_PATTERN.match(v) for v in interval.values())
        ):
            return [f"{label}: every interval needs opens and closes as HH:MM"]
        opens, closes = _minutes(interval["opens"]), _minutes(interval["closes"])
        if opens == closes and (opens != 0 or len(intervals) > 1):
            return [f"{label}: equal opens and closes mean 24 hours and must be 00:00 alone"]
        spans.append((opens, closes if closes > opens else 24 * 60))
    spans.sort()
    if any(spans[i][1] > spans[i + 1][0] for i in range(len(spans) - 1)):
        return [f"{label}: intervals overlap"]
    return []


def _hours_problems(label: str, place: dict[str, Any]) -> list[str]:
    hours, source = place.get("opening_hours"), place.get("hours_source")
    if place.get("kind") != "venue":
        if hours is not None or source is not None:
            return [f"{label}: a nature place has no opening_hours and no hours_source"]
        return []
    if source not in HOURS_SOURCES:
        return [f"{label}: hours_source must be one of {', '.join(HOURS_SOURCES)}"]
    if not isinstance(hours, dict) or set(hours) != set(WEEKDAYS):
        return [f"{label}: a venue needs opening_hours with the seven weekdays"]
    problems = []
    for day in WEEKDAYS:
        problems.extend(_day_problems(f"{label}.opening_hours.{day}", hours[day]))
    if not any(hours[day] for day in WEEKDAYS):
        problems.append(f"{label}: opening_hours is closed on every day")
    return problems


def _access_problems(label: str, place: dict[str, Any]) -> list[str]:
    access = place.get("access")
    if place.get("kind") == "venue":
        return [] if access is None else [f"{label}: a venue has no access"]
    if not isinstance(access, dict) or set(access) != {
        "season_text",
        "entry_text",
        "pass_required",
    }:
        return [f"{label}: a nature place needs access with season_text, entry_text, pass_required"]
    problems = []
    if not isinstance(access["pass_required"], bool):
        problems.append(f"{label}.access.pass_required: must be a boolean")
    for key, max_length in ACCESS_TEXT_MAX_LENGTH.items():
        if access[key] is not None:
            problems.extend(_text_problems(f"{label}.access.{key}", access[key], max_length))
    return problems


def _place_problems(label: str, place: dict[str, Any], categories: set[str]) -> list[str]:
    problems = []
    if set(place) != PLACE_KEYS:
        problems.append(f"{label}: keys must be exactly {', '.join(sorted(PLACE_KEYS))}")
    kind, subtype = place.get("kind"), place.get("subtype")
    if kind not in SUBTYPES or subtype not in SUBTYPES.get(str(kind), ()):
        problems.append(f"{label}: kind/subtype pair is not allowed")
    names = place.get("names")
    if not isinstance(names, dict) or set(names) != set(NAME_LANGUAGES):
        problems.append(f"{label}: names must have exactly {', '.join(NAME_LANGUAGES)}")
    else:
        for language in NAME_LANGUAGES:
            name = names[language]
            if not isinstance(name, str) or not name.strip() or len(name) > NAME_MAX_LENGTH:
                problems.append(f"{label}.names.{language}: must be 1-{NAME_MAX_LENGTH} characters")
    problems.extend(
        _text_problems(
            f"{label}.short_description",
            place.get("short_description"),
            SHORT_DESCRIPTION_MAX_LENGTH,
        )
    )
    if place.get("how_to_get") is not None:
        problems.extend(
            _text_problems(f"{label}.how_to_get", place["how_to_get"], HOW_TO_GET_MAX_LENGTH)
        )
    address = place.get("address")
    if not isinstance(address, str) or not (
        ADDRESS_MIN_LENGTH <= len(address.strip()) <= ADDRESS_MAX_LENGTH
    ):
        problems.append(
            f"{label}: address must be {ADDRESS_MIN_LENGTH}-{ADDRESS_MAX_LENGTH} characters"
        )
    lat, lng = place.get("lat"), place.get("lng")
    if not isinstance(lat, float) or not isinstance(lng, float):
        problems.append(f"{label}: lat and lng must be numbers with a fraction")
    elif not (MIN_LAT <= lat <= MAX_LAT and MIN_LNG <= lng <= MAX_LNG):
        problems.append(f"{label}: the point lies outside the Almaty area")
    place_categories = place.get("categories")
    if (
        not isinstance(place_categories, list)
        or not place_categories
        or len(set(place_categories)) != len(place_categories)
        or not set(place_categories) <= categories
    ):
        problems.append(f"{label}: categories must be distinct slugs of seed/catalogs")
    problems.extend(_hours_problems(label, place))
    problems.extend(_access_problems(label, place))
    return problems


def validate(places: Any, categories: set[str]) -> list[str]:
    if not isinstance(places, list) or not places:
        return ["places.json: must be a non-empty list"]
    problems: list[str] = []
    seen_slugs: set[str] = set()
    seen_names: set[str] = set()
    for index, place in enumerate(places):
        label = f"places.json[{index}]"
        if not isinstance(place, dict):
            problems.append(f"{label}: must be an object")
            continue
        slug = place.get("slug")
        if not isinstance(slug, str) or not SLUG_PATTERN.match(slug) or len(slug) > 64:
            problems.append(f"{label}: slug must match {SLUG_PATTERN.pattern}")
        elif slug in seen_slugs:
            problems.append(f"{label}: duplicate slug {slug}")
        else:
            seen_slugs.add(slug)
            label = f"places.json[{slug}]"
        problems.extend(_place_problems(label, place, categories))
        names = place.get("names")
        english = names.get("en") if isinstance(names, dict) else None
        if isinstance(english, str):
            # The loader finds an existing place by its English name.
            if english in seen_names:
                problems.append(f"{label}: duplicate English name {english!r}")
            seen_names.add(english)
    return problems


def load_category_slugs(path: Path = CATEGORIES_FILE) -> set[str]:
    return {item["slug"] for item in json.loads(path.read_text(encoding="utf-8"))}


def main(argv: list[str]) -> int:
    directory = Path(argv[0]) if argv else SEED_DIR
    path = directory / "places.json"
    if not path.is_file():
        print(f"seed-check: {path} is missing", file=sys.stderr)
        return 1
    try:
        places = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        print(f"seed-check error: places.json: {error}", file=sys.stderr)
        return 1
    problems = validate(places, load_category_slugs())
    for problem in problems:
        print(f"seed-check error: {problem}", file=sys.stderr)
    if problems:
        return 1
    venues = sum(1 for place in places if place["kind"] == "venue")
    estimates = sum(1 for place in places if place["hours_source"] == "estimate")
    print(
        f"seed-check: places OK: {len(places)} places "
        f"({len(places) - venues} nature, {venues} venues, {estimates} with estimated hours)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
