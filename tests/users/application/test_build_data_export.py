import asyncio
import json
import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.identity import IdentityProvider, PhoneStatus
from app.modules.users.application.use_cases.build_data_export import BuildDataExportUseCase
from app.modules.users.domain.entities import ConsentRecord, DocumentVersion, NewAcknowledgment
from app.modules.users.domain.enums import (
    AcknowledgmentType,
    ConsentMethod,
    ConsentType,
    DataExportStatus,
)
from app.modules.users.domain.exceptions import AppAccountMissingError
from tests.users.fakes import (
    ConsentRepositoryFake,
    DataExportRepositoryFake,
    DataExportStorageFake,
    OutboxSpy,
    make_data_export,
    make_exported_account,
)

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
USER_ID = uuid4()
OTHER_USER_ID = uuid4()
OWN_PHONE = "+77010000001"
OTHER_PHONE = "+77010000002"
USE_CASE_LOGGER = "app.modules.users.application.use_cases.build_data_export"
TERMS = DocumentVersion(document_type="terms_of_service", version="1.0")
RULES = DocumentVersion(document_type="community_rules", version="1.0")


class IdentityReaderFake:
    async def get_sign_in_methods(self, user_id: UUID) -> tuple[IdentityProvider, ...]:
        return ("phone", "google") if user_id == USER_ID else ("apple",)

    async def get_phone_status(self, user_ids: Sequence[UUID]) -> Mapping[UUID, PhoneStatus]:
        phones = {
            USER_ID: PhoneStatus(phone_verified=True, phone_e164=OWN_PHONE),
            OTHER_USER_ID: PhoneStatus(phone_verified=True, phone_e164=OTHER_PHONE),
        }
        return {user_id: phones[user_id] for user_id in user_ids if user_id in phones}


class ProviderFake:
    def __init__(self, module: str, data: Mapping[str, object]) -> None:
        self.module = module
        self.data = data
        self.asked: list[UUID] = []

    async def export_user_data(self, user_id: UUID) -> Mapping[str, object]:
        self.asked.append(user_id)
        return self.data


class FailingProvider(ProviderFake):
    async def export_user_data(self, user_id: UUID) -> Mapping[str, object]:
        raise RuntimeError("synthetic provider failure")


def _consent(
    user_id: UUID, consent_type: ConsentType, granted: bool, method: ConsentMethod, at: datetime
) -> ConsentRecord:
    return ConsentRecord(
        id=uuid4(),
        user_id=user_id,
        consent_type=consent_type,
        granted=granted,
        documents=(TERMS,) if granted else (),
        method=method,
        recorded_at=at,
    )


def _consents() -> ConsentRepositoryFake:
    consents = ConsentRepositoryFake(
        _consent(USER_ID, ConsentType.C5, False, ConsentMethod.SETTINGS, NOW - timedelta(days=1)),
        _consent(
            USER_ID, ConsentType.C1, True, ConsentMethod.REGISTRATION, NOW - timedelta(days=30)
        ),
        _consent(
            USER_ID, ConsentType.C5, True, ConsentMethod.REGISTRATION, NOW - timedelta(days=30)
        ),
        _consent(OTHER_USER_ID, ConsentType.C1, True, ConsentMethod.REGISTRATION, NOW),
    )
    asyncio.run(
        consents.insert_or_get_acknowledgment(
            USER_ID,
            NewAcknowledgment(
                type=AcknowledgmentType.PARTICIPANT,
                documents=(TERMS, RULES),
                documents_key="community_rules:1.0,terms_of_service:1.0",
            ),
            NOW - timedelta(days=10),
        )
    )
    asyncio.run(
        consents.insert_or_get_acknowledgment(
            OTHER_USER_ID,
            NewAcknowledgment(
                type=AcknowledgmentType.ORGANIZER, documents=(TERMS,), documents_key="other"
            ),
            NOW,
        )
    )
    return consents


class Setup:
    def __init__(
        self,
        *,
        status: DataExportStatus = DataExportStatus.PREPARING,
        attempts: int = 0,
        store_failures: int = 0,
        providers: Sequence[ProviderFake] = (),
        with_account: bool = True,
        deleted_account: bool = False,
    ) -> None:
        self.export = make_data_export(user_id=USER_ID, status=status, attempts=attempts)
        self.exports = DataExportRepositoryFake(
            self.export,
            accounts=[
                make_exported_account(USER_ID, is_deleted=deleted_account),
                make_exported_account(OTHER_USER_ID),
            ]
            if with_account
            else [],
        )
        self.storage = DataExportStorageFake(failures=store_failures)
        self.outbox = OutboxSpy()
        self.use_case = BuildDataExportUseCase(
            self.exports,
            _consents(),
            IdentityReaderFake(),
            {provider.module: provider for provider in providers},
            self.storage,
            self.outbox,
            clock=lambda: NOW,
        )

    def run(self) -> None:
        asyncio.run(self.use_case.execute(self.export.id))

    @property
    def stored(self) -> Any:
        return self.exports.exports[self.export.id]

    @property
    def key(self) -> str:
        return f"exports/{USER_ID}/{self.export.id}.json"


def test_the_build_writes_the_file_and_marks_the_export_ready() -> None:
    setup = Setup()

    setup.run()

    body, content_type = setup.storage.objects[setup.key]
    assert content_type == "application/json"
    stored = setup.stored
    assert (stored.status, stored.attempts, stored.object_key, stored.size_bytes) == (
        DataExportStatus.READY,
        1,
        setup.key,
        len(body),
    )
    assert (stored.ready_at, stored.link_expires_at) == (NOW, NOW + timedelta(days=7))
    (event,) = setup.outbox.events
    assert event.name == "users.export.ready"
    assert event.payload == {
        "export_id": setup.export.id,
        "request_id": setup.export.id,
        "user_id": USER_ID,
        "ready_at": NOW,
        "link_expires_at": NOW + timedelta(days=7),
    }
    assert setup.outbox.job_requests == []
    assert setup.exports.locked == [setup.export.id]


def test_the_users_section_holds_the_owners_data_and_nobody_elses() -> None:
    setup = Setup()

    setup.run()

    body = setup.storage.objects[setup.key][0]
    text = body.decode("utf-8")
    document = json.loads(text)
    account = make_exported_account(USER_ID)
    assert list(document) == ["users"]
    assert document["users"] == {
        "profile": {
            "display_name": "Synthetic Person",
            "date_of_birth": "1990-01-01",
            "gender": "female",
            "city_id": str(account.city_id),
            "interest_ids": [str(account.interest_ids[0])],
            "spoken_languages": ["ru", "kk"],
            "commercial": {"is_commercial": True, "set_by": "user"},
            "created_at": "2026-01-15T09:30:00+00:00",
        },
        "settings": {
            "interface_language": "system",
            "effective_language": "kk",
            "feed_mode": "non_personalized",
        },
        "consents": [
            {
                "consent_type": consent_type,
                "granted": granted,
                "documents": [{"document_type": "terms_of_service", "version": "1.0"}]
                if granted
                else [],
                "method": method,
                "recorded_at": at.isoformat(),
            }
            for consent_type, granted, method, at in (
                ("c1", True, "registration", NOW - timedelta(days=30)),
                ("c5", True, "registration", NOW - timedelta(days=30)),
                ("c5", False, "settings", NOW - timedelta(days=1)),
            )
        ],
        "acknowledgments": [
            {
                "type": "participant",
                "documents": [
                    {"document_type": "terms_of_service", "version": "1.0"},
                    {"document_type": "community_rules", "version": "1.0"},
                ],
                "accepted_at": (NOW - timedelta(days=10)).isoformat(),
            }
        ],
        "phone_status": {"phone_verified": True, "phone_e164": OWN_PHONE},
        "sign_in_methods": ["phone", "google"],
    }
    assert str(OTHER_USER_ID) not in text
    assert OTHER_PHONE not in text
    assert "apple" not in text
    # Sorted keys, UTF-8.
    assert text == json.dumps(document, ensure_ascii=False, sort_keys=True)


def test_a_provider_section_appears_under_its_module_key() -> None:
    events = ProviderFake("events", {"organized": [{"title": "Прогулка"}]})
    chats = ProviderFake("chats", {"messages": []})
    setup = Setup(providers=[events, chats])

    setup.run()

    document = json.loads(setup.storage.objects[setup.key][0])
    assert set(document) == {"users", "events", "chats"}
    assert document["events"] == {"organized": [{"title": "Прогулка"}]}
    assert document["chats"] == {"messages": []}
    assert events.asked == chats.asked == [USER_ID]
    assert "Прогулка".encode() in setup.storage.objects[setup.key][0]


@pytest.mark.parametrize("status", [DataExportStatus.READY, DataExportStatus.EXPIRED])
def test_an_export_that_is_no_longer_preparing_is_left_alone(status: DataExportStatus) -> None:
    setup = Setup(status=status, attempts=1)

    setup.run()

    assert setup.stored == setup.export
    assert (setup.storage.objects, setup.outbox.events, setup.outbox.job_requests) == ({}, [], [])


def test_an_unknown_export_is_a_no_op() -> None:
    setup = Setup()

    asyncio.run(setup.use_case.execute(uuid4()))

    assert setup.stored == setup.export
    assert setup.storage.objects == {}


def test_a_store_that_is_down_keeps_the_attempt_and_schedules_a_retry(
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup = Setup(store_failures=1)

    with caplog.at_level(logging.WARNING, logger=USE_CASE_LOGGER):
        setup.run()

    assert (setup.stored.status, setup.stored.attempts) == (DataExportStatus.PREPARING, 1)
    assert setup.outbox.events == []
    (job,) = setup.outbox.job_requests
    assert (job.job_name, dict(job.args), job.schedule_at, job.queueing_lock) == (
        "users.build_data_export",
        {"export_id": setup.export.id},
        NOW + timedelta(seconds=2),
        f"users.build_data_export:{setup.export.id}:2",
    )
    assert [record.getMessage().split()[0] for record in caplog.records] == [
        "data_export_build_retry_scheduled"
    ]


def test_the_backoff_grows_with_the_attempts() -> None:
    setup = Setup(attempts=4, store_failures=1)

    setup.run()

    (job,) = setup.outbox.job_requests
    assert setup.stored.attempts == 5
    assert job.schedule_at == NOW + timedelta(seconds=32)
    assert job.queueing_lock == f"users.build_data_export:{setup.export.id}:6"


def test_the_retry_builds_the_file() -> None:
    setup = Setup(store_failures=1)

    setup.run()
    setup.run()

    assert (setup.stored.status, setup.stored.attempts) == (DataExportStatus.READY, 2)
    assert [event.name for event in setup.outbox.events] == ["users.export.ready"]


def test_the_tenth_failed_attempt_gives_up(caplog: pytest.LogCaptureFixture) -> None:
    setup = Setup(attempts=9, store_failures=1)

    with caplog.at_level(logging.WARNING, logger=USE_CASE_LOGGER):
        setup.run()

    assert (setup.stored.status, setup.stored.attempts) == (DataExportStatus.PREPARING, 10)
    assert (setup.outbox.job_requests, setup.outbox.events) == ([], [])
    (record,) = caplog.records
    assert record.levelno == logging.ERROR
    assert record.getMessage().startswith("data_export_build_gave_up ")


def test_the_document_is_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    setup = Setup(providers=[ProviderFake("events", {"secret_note": "synthetic-private-note"})])

    with caplog.at_level(logging.DEBUG):
        setup.run()

    logs = "\n".join(record.getMessage() for record in caplog.records)
    assert "data_export_built" in logs
    for private in ("Synthetic Person", "1990-01-01", OWN_PHONE, "synthetic-private-note"):
        assert private not in logs


def test_a_failing_provider_fails_the_run_so_the_worker_retries_it() -> None:
    setup = Setup(providers=[FailingProvider("events", {})])

    with pytest.raises(RuntimeError):
        setup.run()

    assert (setup.storage.objects, setup.outbox.events) == ({}, [])
    assert setup.stored.status is DataExportStatus.PREPARING


def test_an_export_without_its_account_row_is_a_defect() -> None:
    setup = Setup(with_account=False)

    with pytest.raises(AppAccountMissingError):
        setup.run()


def test_an_erased_account_closes_the_export_without_a_file_or_an_event(
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup = Setup(deleted_account=True, providers=[ProviderFake("events", {"a": 1})])

    with caplog.at_level(logging.INFO, logger=USE_CASE_LOGGER):
        setup.run()

    assert setup.stored.status is DataExportStatus.EXPIRED
    assert (setup.stored.object_key, setup.stored.attempts) == (None, 0)
    assert (setup.storage.objects, setup.outbox.events, setup.outbox.job_requests) == ({}, [], [])
    (record,) = caplog.records
    assert record.levelno == logging.INFO
    assert record.getMessage().startswith("data_export_skipped_deleted_account ")


@pytest.mark.parametrize(
    "data",
    [
        ["not", "a", "mapping"],
        {"value": float("nan")},
        {"value": float("inf")},
        {"value": object()},
        {1: "not a string key"},
        {"nested": {"a": 1, 2: "b"}},
    ],
    ids=["list", "nan", "infinity", "object", "int_key", "mixed_nested_keys"],
)
def test_a_provider_that_returns_data_that_is_not_json_names_its_module(
    data: Any, caplog: pytest.LogCaptureFixture
) -> None:
    setup = Setup(providers=[ProviderFake("events", {}), ProviderFake("chats", data)])

    with caplog.at_level(logging.ERROR, logger=USE_CASE_LOGGER), pytest.raises(ValueError):
        setup.run()

    (record,) = caplog.records
    assert record.getMessage().startswith("data_export_provider_failed module=chats ")
    assert (setup.storage.objects, setup.outbox.events) == ({}, [])
    assert setup.stored.status is DataExportStatus.PREPARING


def test_a_provider_that_raises_names_its_module_and_the_error_passes_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup = Setup(providers=[FailingProvider("events", {})])

    with caplog.at_level(logging.ERROR, logger=USE_CASE_LOGGER), pytest.raises(RuntimeError):
        setup.run()

    (record,) = caplog.records
    assert record.getMessage().startswith("data_export_provider_failed module=events ")
    assert "synthetic provider failure" not in record.getMessage()
