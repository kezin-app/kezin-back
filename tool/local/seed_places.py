"""Load the Almaty places of `seed/places/places.json` into a development server.

Usage (from backend/):
    python3 -m tool.local.seed_places --api-url https://dev-api.bakberdi.dev --admin-email <staff e-mail>

Runs from your machine through `POST /v1/admin/places`, so every place passes the same validation
as one typed in the admin, gets its district from its point and leaves an audit entry. It needs a
staff account (`STAFF_PASSWORD` or a prompt) and refuses a host that is not `localhost` or
`dev-*`: some opening hours in the file are estimates (`hours_source`), and the API stamps every
created place as confirmed today. A rerun skips the places that already exist (matched by their
English name), so it never overwrites an edit made in the admin. `--dry-run` only lists what
would be created.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from tool.local.seed_demo_data import Api, staff_sign_in

SEED_FILE = Path(__file__).resolve().parents[2] / "seed" / "places" / "places.json"
PAGE_LIMIT = 100
TEXT_LANGUAGES = ("ru", "kk", "en")


def load_places(path: Path = SEED_FILE) -> list[dict[str, Any]]:
    places: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return places


def _text(value: dict[str, str] | None) -> dict[str, str | None] | None:
    """The request wants every language key; a language the seed leaves out stays null."""
    if value is None:
        return None
    return {language: value.get(language) for language in TEXT_LANGUAGES}


def place_body(place: dict[str, Any], city_id: str, category_ids: dict[str, str]) -> dict[str, Any]:
    """The `AdminPlaceUpsertRequest` body of one seed place."""
    access = place["access"]
    return {
        "city_id": city_id,
        "district_id": None,
        "kind": place["kind"],
        "subtype": place["subtype"],
        "names": place["names"],
        "short_description": _text(place["short_description"]),
        "description": None,
        "how_to_get": _text(place["how_to_get"]),
        "tips": None,
        "address": place["address"],
        "point": {"lat": place["lat"], "lng": place["lng"]},
        "opening_hours": place["opening_hours"],
        "hours_exceptions": [],
        "access": None
        if access is None
        else {
            "season_text": _text(access["season_text"]),
            "season_start": None,
            "season_end": None,
            "entry_text": _text(access["entry_text"]),
            "pass_required": access["pass_required"],
        },
        "photos": [],
        "category_ids": [category_ids[slug] for slug in place["categories"]],
        "confirm_checked": True,
    }


def existing_names(api: Api, token: str) -> set[str]:
    names: set[str] = set()
    page = 1
    while True:
        listed = api.call(
            "GET",
            f"/admin/places?limit={PAGE_LIMIT}&page_number={page}",
            token=token,
            headers={"Accept-Language": "en"},
        )
        names.update(item["name"] for item in listed["items"])
        if not listed["pagination"]["has_next"]:
            return names
        page += 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Load the Almaty places seed into a development server through the API."
    )
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--admin-email", required=True)
    parser.add_argument(
        "--dry-run", action="store_true", help="List the places that would be created."
    )
    args = parser.parse_args()

    host = urlsplit(args.api_url).hostname or ""
    if not (host.startswith("dev-") or host in {"localhost", "127.0.0.1"}):
        print("Refusing to seed: the API host must be localhost or start with 'dev-'.")
        return 1

    places = load_places()
    password = os.environ.get("STAFF_PASSWORD") or getpass.getpass("Staff password: ")
    api = Api(args.api_url)
    city_id = str(api.call("GET", "/catalogs/cities")["items"][0]["id"])
    categories = api.call("GET", "/catalogs/categories?limit=100")["items"]
    category_ids = {str(item["slug"]): str(item["id"]) for item in categories}
    missing = sorted({slug for place in places for slug in place["categories"]} - set(category_ids))
    if missing:
        print(f"Refusing to seed: the server has no categories {', '.join(missing)}.")
        return 1

    token = staff_sign_in(api, args.admin_email, password)
    known = existing_names(api, token)
    created = 0
    for place in places:
        name = place["names"]["en"]
        if name in known:
            continue
        if not args.dry_run:
            api.call("POST", "/admin/places", place_body(place, city_id, category_ids), token=token)
        created += 1
        print(f"  place: {name}")
    verb = "would be created" if args.dry_run else "created"
    print(f"{created} places {verb}, {len(places) - created} already there.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
