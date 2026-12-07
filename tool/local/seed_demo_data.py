from __future__ import annotations

import argparse
import getpass
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

PHONE_PREFIX = "+7700555"
DRAFT_NAMESPACE = uuid.UUID("6f1c1d2e-0b7a-4c55-9d0e-6a3f4e2b9c11")
PILOT_PARAMETER = "events.pilot_pre_review_enabled"

USER_NAMES = [
    "Aigerim",
    "Daniyar",
    "Madina",
    "Arman",
    "Aliya",
    "Timur",
    "Dana",
    "Nurlan",
    "Kamila",
    "Yerlan",
    "Asel",
    "Ruslan",
]

PLACES = [
    (
        "park",
        "nature",
        "Парк имени Горького",
        "Горький саябағы",
        "Gorky Park",
        "ул. Гоголя, 1",
        43.2616,
        76.9702,
    ),
    (
        "park",
        "nature",
        "Парк 28 панфиловцев",
        "28 панфиловшылар саябағы",
        "Panfilov Park",
        "ул. Гоголя, 40",
        43.2587,
        76.9535,
    ),
    ("mountain", "nature", "Кок-Тобе", "Көктөбе", "Kok Tobe", "пр. Достык, 104", 43.2330, 76.9760),
    (
        "trail",
        "nature",
        "Тропа здоровья в Медеу",
        "Медеу денсаулық соқпағы",
        "Medeu health trail",
        "ул. Горная, 465",
        43.1576,
        77.0590,
    ),
    (
        "park",
        "nature",
        "Ботанический сад",
        "Ботаникалық бақ",
        "Botanical Garden",
        "ул. Тимирязева, 36",
        43.2220,
        76.9150,
    ),
    (
        "cafe",
        "venue",
        "Демо-кофейня на Арбате",
        "Арбаттағы демо кофехана",
        "Demo Arbat coffee house",
        "ул. Жибек Жолы, 85",
        43.2620,
        76.9450,
    ),
    (
        "anticafe",
        "venue",
        "Демо-антикафе",
        "Демо антикафе",
        "Demo anticafe",
        "ул. Кабанбай батыра, 88",
        43.2495,
        76.9420,
    ),
    (
        "sports_hall",
        "venue",
        "Демо-спортзал",
        "Демо спорт залы",
        "Demo sports hall",
        "пр. Абая, 48",
        43.2400,
        76.9130,
    ),
]

EVENTS = [
    ("Утренняя прогулка в парке", "Спокойная прогулка и знакомство. Берите удобную обувь и воду."),
    ("Настольные игры вечером", "Играем в простые настольные игры, правила объясним на месте."),
    ("Поход на Кок-Тобе пешком", "Поднимаемся не спеша, наверху делаем фотографии и отдыхаем."),
    ("Разговорный клуб английского", "Говорим по-английски на повседневные темы, уровень любой."),
    ("Волейбол по выходным", "Дружеская игра без сильной конкуренции, мяч уже есть."),
    ("Кофе и книги", "Обсуждаем прочитанное за месяц и обмениваемся книгами."),
    ("Пробежка вокруг сада", "Лёгкий темп, около пяти километров, после разминка вместе."),
    ("Скетчинг на свежем воздухе", "Рисуем город с натуры, подойдёт любой блокнот и карандаш."),
    ("Вечер настольного тенниса", "Играем по очереди парами, ракетки можно взять на месте."),
    ("Фотопрогулка по центру", "Гуляем по центру и снимаем на телефоны и камеры."),
]


class ApiError(Exception):
    def __init__(self, status: int, body: dict[str, Any]) -> None:
        super().__init__(f"{status}: {body}")
        self.status = status
        self.body = body

    @property
    def error_code(self) -> str:
        return str(self.body.get("details", {}).get("error_code", ""))


class Api:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies))

    def call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        token: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        request_headers = {"Accept-Language": "ru", **(headers or {})}
        if token:
            request_headers["Authorization"] = f"Bearer {token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            request_headers["Content-Type"] = "application/json"
        while True:
            request = urllib.request.Request(
                f"{self.base_url}/v1{path}", data=data, headers=request_headers, method=method
            )
            try:
                with self.opener.open(request, timeout=30) as response:
                    payload = response.read()
                    return json.loads(payload) if payload else {}
            except urllib.error.HTTPError as error:
                payload = error.read()
                try:
                    parsed = json.loads(payload)
                except json.JSONDecodeError:
                    parsed = {"message": payload.decode(errors="replace")}
                if error.code != 429:
                    raise ApiError(error.code, parsed) from error
                print("  rate limited, waiting 20 s")
                time.sleep(20)


def staff_sign_in(api: Api, email: str, password: str) -> str:
    response = api.call("POST", "/admin/auth/sign-in", {"email": email, "password": password})
    return str(response["access_token"])


def set_pilot_review(api: Api, token: str, enabled: bool) -> None:
    api.call(
        "PUT",
        f"/admin/app-config/parameters/{PILOT_PARAMETER}",
        {"bool_value": enabled, "int_value": None, "reason": "demo data seeding"},
        token=token,
    )


def create_places(api: Api, token: str, city_id: str, category_ids: list[str]) -> list[str]:
    listed = api.call(
        "GET", "/admin/places?limit=100", token=token, headers={"Accept-Language": "en"}
    )
    existing = {item["name"]: item["place_id"] for item in listed["items"]}
    place_ids = []
    for index, (subtype, kind, ru, kk, en, address, lat, lng) in enumerate(PLACES):
        if en in existing:
            place_ids.append(existing[en])
            continue
        is_venue = kind == "venue"
        week = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
        response = api.call(
            "POST",
            "/admin/places",
            {
                "city_id": city_id,
                "district_id": None,
                "kind": kind,
                "subtype": subtype,
                "names": {"ru": ru, "kk": kk, "en": en},
                "short_description": {"ru": "Демонстрационное место.", "kk": None, "en": None},
                "description": None,
                "how_to_get": None,
                "tips": None,
                "address": address,
                "point": {"lat": lat, "lng": lng},
                "opening_hours": {day: [{"opens": "09:00", "closes": "22:00"}] for day in week}
                if is_venue
                else None,
                "hours_exceptions": [],
                "access": None
                if is_venue
                else {
                    "season_text": None,
                    "season_start": None,
                    "season_end": None,
                    "entry_text": None,
                    "pass_required": False,
                },
                "photos": [],
                "category_ids": [category_ids[index % len(category_ids)]],
                "confirm_checked": True,
            },
            token=token,
        )
        place_ids.append(response["place_id"])
        print(f"  place: {en}")
    return place_ids


def document_refs(versions: dict[str, str], *types: str) -> list[dict[str, str]]:
    return [{"document_type": name, "version": versions[name]} for name in types]


def sign_in_user(
    api: Api,
    index: int,
    code: str,
    city_id: str,
    category_ids: list[str],
    versions: dict[str, str],
) -> str:
    phone = f"{PHONE_PREFIX}{index:04d}"
    device = {"platform": "ios", "device_label": "demo seed"}
    challenge = api.call(
        "POST",
        "/auth/sms-code",
        {"phone": phone},
        headers={"X-Client-Instance": f"demo-seed-{uuid.uuid4().hex}"},
    )
    verified = api.call(
        "POST",
        "/auth/sms-code/verify",
        {"otp_request_id": challenge["otp_request_id"], "code": code, "device": device},
    )
    if verified["outcome"] == "signed_in":
        return str(verified["tokens"]["access_token"])
    registered = api.call(
        "POST",
        "/users/registration",
        {
            "registration_token": verified["registration_token"],
            "consents": {
                "c1_granted": True,
                "c5_granted": False,
                "documents": document_refs(
                    versions, "terms_of_service", "privacy_policy", "personal_data_consent"
                ),
            },
            "date_of_birth": f"{1988 + index % 15}-0{1 + index % 9}-15",
            "display_name": USER_NAMES[index % len(USER_NAMES)],
            "interest_ids": [
                category_ids[(index + shift) % len(category_ids)] for shift in range(3)
            ],
            "city_id": city_id,
            "device": device,
        },
    )
    print(f"  user: {USER_NAMES[index % len(USER_NAMES)]} {phone}")
    return str(registered["tokens"]["access_token"])


def acknowledge(api: Api, token: str, kind: str, versions: dict[str, str]) -> None:
    types = ["terms_of_service", "community_rules"]
    if kind == "organizer":
        types.append("organizer_terms")
    try:
        api.call(
            "POST",
            "/users/me/acknowledgments",
            {"type": kind, "accepted": True, "documents": document_refs(versions, *types)},
            token=token,
        )
    except ApiError as error:
        if error.status != 409:
            raise


def create_events(
    api: Api,
    tokens: list[str],
    city_id: str,
    category_ids: list[str],
    place_ids: list[str],
) -> list[tuple[int, str]]:
    today = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    events = []
    for index, (title, description) in enumerate(EVENTS):
        organizer = index % 4
        start = today.replace(hour=6 + index % 8) + timedelta(days=2 + index * 2)
        response = api.call(
            "POST",
            "/events",
            {
                "client_draft_id": str(uuid.uuid5(DRAFT_NAMESPACE, f"{api.base_url}:{title}")),
                "type": "public",
                "title": title,
                "description": description,
                "category_id": category_ids[index % len(category_ids)],
                "languages": ["ru", "kk"] if index % 3 == 0 else ["ru"],
                "start_at": start.isoformat(),
                "end_at": (start + timedelta(hours=2)).isoformat(),
                "city_id": city_id,
                "location": {"place_id": place_ids[index % len(place_ids)], "address": None},
                "meeting_point": None,
                "capacity": 8 + index,
                "join_policy": "approval" if index % 5 == 4 else "open",
                "restriction": None,
                "attributes": None,
                "photos": [],
            },
            token=tokens[organizer],
        )
        events.append((organizer, str(response["event"]["event_id"])))
        print(f"  event: {title} ({response['outcome']})")
    return events


def join_events(api: Api, tokens: list[str], events: list[tuple[int, str]]) -> None:
    joined = 0
    for index, (organizer, event_id) in enumerate(events):
        for step in range(1, 3 + index % 4):
            participant = (organizer + step) % len(tokens)
            try:
                api.call(
                    "POST", f"/events/{event_id}/participation/join", token=tokens[participant]
                )
                joined += 1
            except ApiError as error:
                print(f"  join skipped: {error.error_code or error.status}")
    print(f"  joined: {joined}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fill a development server with demo users, places and events through the API."
    )
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--admin-email", required=True)
    parser.add_argument("--users", type=int, default=12)
    parser.add_argument(
        "--setup-link",
        help="Password setup link of a new staff account; the password you type becomes its password.",
    )
    args = parser.parse_args()

    host = urlsplit(args.api_url).hostname or ""
    if not (host.startswith("dev-") or host in {"localhost", "127.0.0.1"}):
        print("Refusing to seed: the API host must be localhost or start with 'dev-'.")
        return 1

    code = os.environ.get("DEV_OTP_CODE") or getpass.getpass("DEV_OTP_CODE: ")
    password = os.environ.get("STAFF_PASSWORD") or getpass.getpass("Staff password: ")
    api = Api(args.api_url)

    if args.setup_link:
        query = urlsplit(args.setup_link.replace("/#/", "/")).query
        api.call(
            "POST",
            "/admin/auth/password-setup",
            {"setup_token": parse_qs(query)["token"][0], "password": password},
        )

    city_id = api.call("GET", "/catalogs/cities")["items"][0]["id"]
    category_ids = [item["id"] for item in api.call("GET", "/catalogs/categories")["items"]]
    documents = api.call("GET", "/legal-documents?limit=100&language=ru")["items"]
    versions = {item["document_type"]: item["version"] for item in documents}

    print("Places")
    staff_token = staff_sign_in(api, args.admin_email, password)
    place_ids = create_places(api, staff_token, city_id, category_ids)

    print("Users")
    tokens = []
    for index in range(max(args.users, 6)):
        token = sign_in_user(api, index, code, city_id, category_ids, versions)
        acknowledge(api, token, "participant", versions)
        if index < 4:
            acknowledge(api, token, "organizer", versions)
        tokens.append(token)

    print("Events (pilot pre-review is off while they are created)")
    set_pilot_review(api, staff_sign_in(api, args.admin_email, password), False)
    try:
        events = create_events(api, tokens, city_id, category_ids, place_ids)
    finally:
        set_pilot_review(api, staff_sign_in(api, args.admin_email, password), True)

    print("Participants")
    join_events(api, tokens, events)
    return 0


if __name__ == "__main__":
    sys.exit(main())
