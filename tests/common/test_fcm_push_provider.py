import asyncio
import json
import logging
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from firebase_admin import exceptions as firebase_exceptions
from firebase_admin import messaging

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.push import PushNotification
from app.core.integrations import fcm_push_provider
from app.core.integrations.fcm_push_provider import (
    FCM_MAX_MESSAGES_PER_CALL,
    FcmPushProvider,
    to_fcm_message,
    webpush_topic,
)
from app.core.integrations.fcm_settings import FcmSettings
from app.core.integrations.providers import DeferredPushProvider, build_push_provider

FCM_LOGGER = "app.core.integrations.fcm_push_provider"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
SETTINGS = FcmSettings(
    credentials_file="/run/secrets/fcm.json", project_id="kezin-test", http_timeout_seconds=5.0
)
NOTIFICATION_ID = "0b6f7c1e-3c55-4c55-9d1e-6a0f1a2b3c4d"

type SendHandler = Callable[[list[messaging.Message]], list[messaging.SendResponse]]


def _notification(*tokens: str) -> PushNotification:
    return PushNotification(
        device_tokens=tokens,
        notification_type="event_changed",
        payload={"notification_id": NOTIFICATION_ID, "type": "event_changed"},
        title="Встреча изменилась",
        body="Новое время: 19:00",
        collapse_key=NOTIFICATION_ID,
    )


def _accepted() -> messaging.SendResponse:
    return messaging.SendResponse({"name": "projects/kezin-test/messages/1"}, None)


def _failed(error: Exception) -> messaging.SendResponse:
    return messaging.SendResponse(None, error)


class _FirebaseStub:
    """Replaces firebase-admin at the adapter's module boundary; no network call is made."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, handler: SendHandler) -> None:
        self.calls: list[list[messaging.Message]] = []
        self.initialized: list[tuple[object, dict[str, object], str]] = []
        self._apps: dict[str, object] = {}
        self._handler = handler
        monkeypatch.setattr(fcm_push_provider, "get_app", self._get_app)
        monkeypatch.setattr(fcm_push_provider, "initialize_app", self._initialize_app)
        monkeypatch.setattr(fcm_push_provider.credentials, "Certificate", self._certificate)
        monkeypatch.setattr(fcm_push_provider.messaging, "send_each_async", self._send_each_async)

    def _get_app(self, name: str) -> object:
        if name not in self._apps:
            raise ValueError(name)
        return self._apps[name]

    def _initialize_app(self, credential: object, options: dict[str, object], name: str) -> object:
        self.initialized.append((credential, options, name))
        self._apps[name] = object()
        return self._apps[name]

    def _certificate(self, path: str) -> object:
        return ("certificate", path)

    async def _send_each_async(
        self, messages: list[messaging.Message], app: object = None
    ) -> messaging.BatchResponse:
        self.calls.append(messages)
        return messaging.BatchResponse(self._handler(messages))


def test_every_device_accepted_is_counted_and_the_app_is_initialized_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = _FirebaseStub(monkeypatch, lambda messages: [_accepted() for _ in messages])
    provider = FcmPushProvider(SETTINGS)

    first = asyncio.run(provider.send(_notification("token-a", "token-b")))
    second = asyncio.run(provider.send(_notification("token-c")))

    assert (first.accepted_count, first.rejected_tokens) == (2, ())
    assert second.accepted_count == 1
    assert [[m.token for m in call] for call in stub.calls] == [["token-a", "token-b"], ["token-c"]]
    assert stub.initialized == [
        (
            ("certificate", "/run/secrets/fcm.json"),
            {"httpTimeout": 5.0, "projectId": "kezin-test"},
            "kezin-push",
        )
    ]


def test_unregistered_and_invalid_argument_tokens_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _FirebaseStub(
        monkeypatch,
        lambda messages: [
            _accepted(),
            _failed(messaging.UnregisteredError("Requested entity was not found.")),
            _failed(firebase_exceptions.InvalidArgumentError("Invalid registration token")),
        ],
    )

    report = asyncio.run(FcmPushProvider(SETTINGS).send(_notification("ok", "gone", "bad")))

    assert report.accepted_count == 1
    assert report.rejected_tokens == ("gone", "bad")


def test_only_rejected_tokens_is_a_report_not_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    _FirebaseStub(monkeypatch, lambda messages: [_failed(messaging.UnregisteredError("gone"))])

    report = asyncio.run(FcmPushProvider(SETTINGS).send(_notification("gone")))

    assert (report.accepted_count, report.rejected_tokens) == (0, ("gone",))


@pytest.mark.parametrize(
    "error",
    [
        firebase_exceptions.UnavailableError("Service unavailable"),
        firebase_exceptions.DeadlineExceededError("Timed out"),
        messaging.QuotaExceededError("Quota exceeded"),
        messaging.ThirdPartyAuthError("APNs certificate rejected"),
        firebase_exceptions.InternalError("Internal error"),
    ],
)
def test_a_transport_or_provider_failure_with_nothing_accepted_raises_push_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    _FirebaseStub(monkeypatch, lambda messages: [_failed(error) for _ in messages])

    with pytest.raises(DependencyUnavailableError) as raised:
        asyncio.run(FcmPushProvider(SETTINGS).send(_notification("token-a")))

    assert raised.value.dependency == "push"


def test_a_partial_failure_with_an_accepted_device_is_a_delivery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _FirebaseStub(
        monkeypatch,
        lambda messages: [_accepted(), _failed(firebase_exceptions.UnavailableError("down"))],
    )

    report = asyncio.run(FcmPushProvider(SETTINGS).send(_notification("token-a", "token-b")))

    assert (report.accepted_count, report.rejected_tokens) == (1, ())


@pytest.mark.parametrize(
    "error",
    [
        firebase_exceptions.UnknownError("Unknown error while making remote service calls"),
        ValueError("messages must be a list"),
    ],
)
def test_a_failed_batch_call_raises_push_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    def fail(messages: list[messaging.Message]) -> list[messaging.SendResponse]:
        raise error

    _FirebaseStub(monkeypatch, fail)

    with pytest.raises(DependencyUnavailableError):
        asyncio.run(FcmPushProvider(SETTINGS).send(_notification("token-a")))


def test_an_unreadable_key_file_raises_push_unavailable_without_naming_the_path(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    stub = _FirebaseStub(monkeypatch, lambda messages: [_accepted() for _ in messages])

    def unreadable(path: str) -> object:
        raise FileNotFoundError(path)

    monkeypatch.setattr(fcm_push_provider.credentials, "Certificate", unreadable)
    caplog.set_level(logging.INFO, logger=FCM_LOGGER)

    with pytest.raises(DependencyUnavailableError):
        asyncio.run(FcmPushProvider(SETTINGS).send(_notification("token-a")))

    assert stub.calls == []
    assert "push_credentials_unusable" in caplog.text
    assert "/run/secrets" not in caplog.text


def test_no_device_is_a_zero_report_without_a_call(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _FirebaseStub(monkeypatch, lambda messages: [_accepted() for _ in messages])

    report = asyncio.run(FcmPushProvider(SETTINGS).send(_notification()))

    assert report.accepted_count == 0
    assert stub.calls == [] and stub.initialized == []


def test_more_devices_than_one_call_allows_are_sent_in_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = _FirebaseStub(monkeypatch, lambda messages: [_accepted() for _ in messages])
    tokens = tuple(f"token-{index}" for index in range(FCM_MAX_MESSAGES_PER_CALL + 1))

    report = asyncio.run(FcmPushProvider(SETTINGS).send(_notification(*tokens)))

    assert report.accepted_count == len(tokens)
    assert [len(call) for call in stub.calls] == [FCM_MAX_MESSAGES_PER_CALL, 1]


def test_device_tokens_are_never_logged(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_tokens = ("fcm-secret-token-accepted", "fcm-secret-token-gone", "fcm-secret-token-down")

    def mixed(messages: list[messaging.Message]) -> list[messaging.SendResponse]:
        return [
            _accepted(),
            _failed(messaging.UnregisteredError(f"gone {messages[1].token}")),
            _failed(firebase_exceptions.UnavailableError(f"down {messages[2].token}")),
        ]

    _FirebaseStub(monkeypatch, mixed)
    caplog.set_level(logging.DEBUG, logger=FCM_LOGGER)

    asyncio.run(FcmPushProvider(SETTINGS).send(_notification(*secret_tokens)))

    assert "push_sent" in caplog.text
    assert "fcm-secret-token" not in caplog.text
    assert "Встреча" not in caplog.text


def test_the_message_carries_text_data_and_collapse_key_for_every_platform() -> None:
    encoded = messaging._MessagingService.encode_message(
        to_fcm_message(_notification("token-a"), "token-a")
    )

    assert encoded["token"] == "token-a"
    assert encoded["notification"] == {"title": "Встреча изменилась", "body": "Новое время: 19:00"}
    assert encoded["data"] == {"notification_id": NOTIFICATION_ID, "type": "event_changed"}
    assert encoded["android"] == {"priority": "high", "collapse_key": NOTIFICATION_ID}
    assert encoded["apns"]["headers"] == {
        "apns-priority": "10",
        "apns-push-type": "alert",
        "apns-collapse-id": NOTIFICATION_ID,
    }
    assert encoded["webpush"]["headers"] == {
        "Urgency": "high",
        "Topic": webpush_topic(NOTIFICATION_ID),
    }
    assert encoded["webpush"]["notification"] == {
        "title": "Встреча изменилась",
        "body": "Новое время: 19:00",
    }


def test_a_notification_without_text_or_collapse_key_is_data_only() -> None:
    notification = PushNotification(
        device_tokens=("token-a",), notification_type="sync", payload={"kind": "sync"}
    )

    encoded = messaging._MessagingService.encode_message(to_fcm_message(notification, "token-a"))

    assert "notification" not in encoded
    assert encoded["data"] == {"kind": "sync"}
    assert encoded["android"] == {"priority": "high"}
    assert "apns-collapse-id" not in encoded["apns"]["headers"]
    assert "Topic" not in encoded["webpush"]["headers"]
    json.dumps(encoded)


def test_the_web_push_topic_is_short_url_safe_and_stable() -> None:
    topic = webpush_topic(NOTIFICATION_ID)

    assert len(topic) == 32
    assert topic == webpush_topic(NOTIFICATION_ID)
    assert topic != webpush_topic("another-key")
    assert all(character.isalnum() or character in "-_" for character in topic)


def test_the_fcm_provider_is_built_on_the_first_send(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _FirebaseStub(monkeypatch, lambda messages: [_accepted() for _ in messages])

    provider = build_push_provider(
        "fcm",
        fcm_credentials_file=SETTINGS.credentials_file,
        fcm_project_id=SETTINGS.project_id,
        fcm_http_timeout_seconds=SETTINGS.http_timeout_seconds,
    )

    assert isinstance(provider, DeferredPushProvider)
    assert stub.initialized == []
    report = asyncio.run(provider.send(_notification("token-a")))
    assert report.accepted_count == 1
    assert len(stub.initialized) == 1


def test_the_api_process_with_fcm_selected_never_imports_firebase_admin() -> None:
    script = (
        "import sys\n"
        "from app.main import create_app\n"
        "from app.core.dependencies import get_push_provider\n"
        "create_app()\n"
        "get_push_provider()\n"
        "assert 'firebase_admin' not in sys.modules, 'firebase_admin loaded'\n"
    )
    environment = {
        **os.environ,
        "PUSH_PROVIDER": "fcm",
        "FCM_CREDENTIALS_FILE": "/run/secrets/fcm.json",
    }

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr[-2000:]
