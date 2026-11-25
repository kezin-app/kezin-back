import asyncio
import json
import logging
from pathlib import Path

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.geocoding import (
    GeocodingMatchKind,
    GeocodingProvider,
    bbox_contains,
)
from app.common.integrations.push import PushNotification, PushProvider
from app.common.integrations.sms import SmsMessage, SmsProvider
from app.common.responses.error_response import ErrorResponse
from app.core.dependencies import get_geocoding_provider, get_push_provider, get_sms_provider
from app.core.integrations.fakes import (
    FakeGeocodingProvider,
    LoggingPushProvider,
    LoggingSmsProvider,
)
from app.core.integrations.fakes.geocoding import ALMATY_BBOX
from app.core.integrations.fakes.masking import mask_digit_runs, mask_phone_number
from app.main import create_app

FAKES_LOGGER = "app.core.integrations.fakes"
SEED_CITY_FILE = Path(__file__).resolve().parents[2] / "seed" / "catalogs" / "city.json"
PHONE_NUMBER = "+77011234567"
OTP_CODE = "482913"
DEVICE_TOKENS = ("synthetic-device-token-aaaa", "synthetic-device-token-bbbb")
# A part of Almaty that holds only some of the fixture places.
CENTRAL_ALMATY_BBOX = (76.92, 43.23, 76.96, 43.27)


def _fake_logs(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(
        record.getMessage() for record in caplog.records if record.name.startswith(FAKES_LOGGER)
    )


@pytest.mark.parametrize(
    ("phone_number", "masked"),
    [
        ("+77011234567", "…4567"),
        ("+7 701 123 45 67", "…4567"),
        ("8 (701) 123-45-67", "…4567"),
        ("123456789", "…6789"),
        ("12345678", "…"),
        ("1234", "…"),
        ("", "…"),
    ],
)
def test_phone_number_shows_the_last_four_digits_only_of_a_long_number(
    phone_number: str,
    masked: str,
) -> None:
    assert mask_phone_number(phone_number) == masked


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("Код Kezin: 482913", "Код Kezin: ******"),
        ("Код Kezin: 482 913", "Код Kezin: *** ***"),
        ("call +7 701 123 45 67", "call +* *** *** ** **"),
        ("call 8 (701) 123-45-67", "call * (***) ***-**-**"),
        ("PIN 1234, call +77011234567", "PIN ****, call +***********"),
        ("Room 12 at 9:30", "Room 12 at 9:30"),
        ("12 3", "12 3"),
        ("no digits", "no digits"),
    ],
)
def test_digit_sequences_of_four_or_more_digits_are_masked_across_separators(
    text: str,
    masked: str,
) -> None:
    assert mask_digit_runs(text) == masked


def test_fake_sms_logs_masked_recipient_and_text_and_accepts_the_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=FAKES_LOGGER)
    message = SmsMessage(phone_number=PHONE_NUMBER, text=f"Kezin code {OTP_CODE}")

    receipt = asyncio.run(LoggingSmsProvider().send(message))

    logs = _fake_logs(caplog)
    assert receipt.message_id.startswith("fake-")
    assert "recipient=…4567" in logs
    assert "Kezin code ******" in logs
    assert OTP_CODE not in logs
    assert PHONE_NUMBER not in logs
    assert PHONE_NUMBER.removeprefix("+") not in logs


def test_fake_push_logs_count_type_and_payload_keys_without_tokens(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=FAKES_LOGGER)
    notification = PushNotification(
        device_tokens=DEVICE_TOKENS,
        notification_type="event_reminder",
        payload={"event_id": "synthetic-event-id", "kind": "reminder"},
    )

    report = asyncio.run(LoggingPushProvider().send(notification))

    logs = _fake_logs(caplog)
    assert report.accepted_count == 2
    assert report.rejected_tokens == ()
    assert "device_count=2" in logs
    assert "notification_type=event_reminder" in logs
    assert "payload_keys=event_id,kind" in logs
    for token in DEVICE_TOKENS:
        assert token not in logs
    assert "synthetic-event-id" not in logs


def test_push_notification_device_tokens_are_a_tuple() -> None:
    tokens = list(DEVICE_TOKENS)
    notification = PushNotification(tokens, "event_reminder")  # type: ignore[arg-type]
    tokens.append("added-later")

    assert notification.device_tokens == DEVICE_TOKENS


def test_push_notification_payload_is_read_only() -> None:
    payload = {"event_id": "synthetic-event-id"}
    notification = PushNotification(DEVICE_TOKENS, "event_reminder", payload)
    payload["added"] = "later"

    assert dict(notification.payload) == {"event_id": "synthetic-event-id"}
    with pytest.raises(TypeError):
        notification.payload["added"] = "later"  # type: ignore[index]


def test_fake_geocoding_search_is_deterministic_and_logs_only_the_query_length(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=FAKES_LOGGER)
    provider = FakeGeocodingProvider()
    query = "ABAY"

    first = asyncio.run(provider.search(query, "en", ALMATY_BBOX, 3))
    second = asyncio.run(provider.search(query, "en", ALMATY_BBOX, 3))

    logs = _fake_logs(caplog)
    assert first == second
    assert [(match.label, match.kind) for match in first] == [
        ("44 Abay Avenue", GeocodingMatchKind.ADDRESS),
    ]
    assert first[0].address_text == "44 Abay Avenue, Almaty"
    assert f"query_length={len(query)}" in logs
    assert query not in logs


def test_fake_geocoding_search_matches_the_text_in_any_language() -> None:
    matches = asyncio.run(FakeGeocodingProvider().search("көктөбе", "en", None, 5))

    assert [match.label for match in matches] == ["Kok-Tobe"]


@pytest.mark.parametrize("text", ["Baiterek", "", "   "])
def test_fake_geocoding_search_returns_nothing_without_a_match(text: str) -> None:
    assert asyncio.run(FakeGeocodingProvider().search(text, "ru", None, 10)) == []


def test_fake_geocoding_search_stays_inside_the_bbox_and_the_limit() -> None:
    provider = FakeGeocodingProvider()

    inside = asyncio.run(provider.search("almaty", "ru", CENTRAL_ALMATY_BBOX, 10))
    limited = asyncio.run(provider.search("almaty", "ru", None, 2))

    assert inside
    assert all(bbox_contains(CENTRAL_ALMATY_BBOX, match.lat, match.lng) for match in inside)
    assert "Медеу" not in {match.label for match in inside}
    assert len(limited) == 2


def test_fake_geocoding_search_answers_in_russian_for_an_unknown_language() -> None:
    matches = asyncio.run(FakeGeocodingProvider().search("Kok-Tobe", "de", None, 1))

    assert [match.label for match in matches] == ["Кок-Тобе"]


def test_fake_geocoding_search_returns_nothing_outside_almaty() -> None:
    astana_bbox = (71.2, 51.0, 71.7, 51.3)

    assert asyncio.run(FakeGeocodingProvider().search("Abay", "en", astana_bbox, 10)) == []


def test_fake_almaty_bbox_is_the_seed_city_bbox() -> None:
    city = json.loads(SEED_CITY_FILE.read_text(encoding="utf-8"))

    assert ALMATY_BBOX == tuple(city["bbox"])


def test_fake_reverse_geocoding_names_the_nearest_almaty_place() -> None:
    provider = FakeGeocodingProvider()

    assert asyncio.run(provider.reverse(43.2382, 76.9453, "en")) == "Republic Square, Almaty"
    assert asyncio.run(provider.reverse(43.2382, 76.9453, "kk")) == "Республика алаңы, Алматы"


def test_fake_reverse_geocoding_answers_none_outside_almaty(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=FAKES_LOGGER)

    address = asyncio.run(FakeGeocodingProvider().reverse(51.1694, 71.4491, "ru"))

    logs = _fake_logs(caplog)
    assert address is None
    assert "found=no" in logs
    assert "51.1694" not in logs
    assert "71.4491" not in logs


@pytest.mark.parametrize(
    ("provider", "dependency"),
    [
        (LoggingSmsProvider(fail=True), "sms"),
        (LoggingPushProvider(fail=True), "push"),
        (FakeGeocodingProvider(fail=True), "geocoding"),
    ],
)
def test_a_failing_fake_raises_the_port_failure(provider: object, dependency: str) -> None:
    async def call() -> None:
        if isinstance(provider, LoggingSmsProvider):
            await provider.send(SmsMessage(PHONE_NUMBER, "text"))
        elif isinstance(provider, LoggingPushProvider):
            await provider.send(PushNotification(DEVICE_TOKENS, "event_reminder"))
        elif isinstance(provider, FakeGeocodingProvider):
            await provider.search("Abay", "en", None, 1)

    with pytest.raises(DependencyUnavailableError) as error:
        asyncio.run(call())

    assert error.value.dependency == dependency


def test_fake_reverse_geocoding_failure_raises_the_port_failure() -> None:
    with pytest.raises(DependencyUnavailableError) as error:
        asyncio.run(FakeGeocodingProvider(fail=True).reverse(43.2382, 76.9453, "en"))

    assert error.value.dependency == "geocoding"


def test_a_failing_provider_surfaces_as_503_dependency_unavailable() -> None:
    application = create_app()

    async def use_providers(
        sms: SmsProvider = Depends(get_sms_provider),
        push: PushProvider = Depends(get_push_provider),
        geocoding: GeocodingProvider = Depends(get_geocoding_provider),
    ) -> None:
        await sms.send(SmsMessage(PHONE_NUMBER, "text"))
        await push.send(PushNotification(DEVICE_TOKENS, "event_reminder"))
        await geocoding.search("Abay", "en", None, 1)

    application.add_api_route("/synthetic-provider-outage", use_providers)
    client = TestClient(application, raise_server_exceptions=False)
    outages = {
        get_sms_provider: lambda: LoggingSmsProvider(fail=True),
        get_push_provider: lambda: LoggingPushProvider(fail=True),
        get_geocoding_provider: lambda: FakeGeocodingProvider(fail=True),
    }

    for dependency, failing_provider in outages.items():
        application.dependency_overrides = {dependency: failing_provider}
        response = client.get("/synthetic-provider-outage")

        body = ErrorResponse.model_validate(response.json())
        assert response.status_code == 503
        assert body.details.error_code == "DEPENDENCY_UNAVAILABLE"
