"""`/v1/admin/legal-documents` through the real app, staff sign-in, audits and the migrated
tables (stories 6-6 to 6-9; BRQ-14 4.6, 4.7, A3, R4, R6; BRQ-13 R6). The seeded first versions
stay as they are: every version a test creates is deleted again."""

import asyncio
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.outbox.models import OutboxEventModel
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.legal_documents.domain.rules.versions import parse_version
from app.modules.legal_documents.infrastructure.persistence.sqlalchemy_models import (
    LegalDocumentTextModel,
    LegalDocumentVersionModel,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserConsentRecordModel,
    UserModel,
)
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import app_profile_fields, auth_headers, run_db_operation
from tests.outbox_harness import OutboxHarness
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

VERSIONS = "/v1/admin/legal-documents/versions"


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


@pytest.fixture()
def created() -> Generator[list[UUID]]:
    """Ids of the versions a test created; deleted with their texts afterwards."""
    ids: list[UUID] = []
    yield ids
    if ids:
        remove_outbox_events(ids)
        remove_versions(*ids)


def remove_versions(*version_ids: UUID) -> None:
    async def run(session: AsyncSession) -> None:
        await session.execute(
            delete(LegalDocumentTextModel).where(LegalDocumentTextModel.version_id.in_(version_ids))
        )
        await session.execute(
            delete(LegalDocumentVersionModel).where(LegalDocumentVersionModel.id.in_(version_ids))
        )
        await session.commit()

    run_db_operation(run)


def staff_headers(client: TestClient, role: str = "admin") -> tuple[Staff, dict[str, str]]:
    staff = Staff(role)
    response = staff.sign_in(client)
    assert response.status_code == 200, response.text
    return staff, auth_headers(response.json()["access_token"])


def next_version(document_type: str) -> str:
    """A major version above every stored version of the type."""

    async def run(session: AsyncSession) -> str:
        rows = await session.scalars(
            select(LegalDocumentVersionModel.version).where(
                LegalDocumentVersionModel.document_type == document_type
            )
        )
        major = max((parse_version(value)[0] for value in rows), default=0)
        return f"{major + 1}.0"

    return run_db_operation(run)


def audit_actions(object_id: UUID) -> list[AuditActionEntryModel]:
    async def run(session: AsyncSession) -> list[AuditActionEntryModel]:
        rows = await session.scalars(
            select(AuditActionEntryModel)
            .where(AuditActionEntryModel.object_id == object_id)
            .order_by(AuditActionEntryModel.seq)
        )
        return list(rows)

    return run_db_operation(run)


def version_count() -> int:
    async def run(session: AsyncSession) -> int:
        return int(
            await session.scalar(select(func.count()).select_from(LegalDocumentVersionModel)) or 0
        )

    return run_db_operation(run)


def create(
    client: TestClient,
    headers: dict[str, str],
    created: list[UUID],
    *,
    document_type: str = "privacy_policy",
    version: str | None = None,
    requires_reconsent: bool = False,
) -> httpx.Response:
    response = client.post(
        VERSIONS,
        headers=headers,
        json={
            "document_type": document_type,
            "version": version or next_version(document_type),
            "requires_reconsent": requires_reconsent,
        },
    )
    if response.status_code == 201:
        created.append(UUID(response.json()["version"]["version_id"]))
    return response


# Story 6-6: list, read and create.


def test_an_admin_creates_a_draft_audited_with_the_staff_id(
    client: TestClient, created: list[UUID]
) -> None:
    staff, headers = staff_headers(client)
    version = next_version("privacy_policy")

    response = create(client, headers, created, version=version, requires_reconsent=True)

    assert response.status_code == 201, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminLegalDocumentVersionResponse")
    summary = body["version"]
    assert summary["status"] == "draft"
    assert summary["version"] == version
    assert summary["requires_reconsent"] is True
    assert summary["languages"] == []
    assert summary["effective_at"] is None
    assert body["texts"] == []
    [entry] = audit_actions(created[0])
    assert entry.action == "legal_documents.version.created"
    assert entry.actor_id == staff.user_id
    assert entry.details["version"] == version


def test_an_existing_or_lower_number_is_refused_and_nothing_is_written(
    client: TestClient, created: list[UUID]
) -> None:
    _, headers = staff_headers(client)
    before = version_count()

    exists = create(client, headers, created, version="1.0")
    lower = create(client, headers, created, version="0.9")

    assert_error_response(exists, status=409, error_code="LEGAL_DOCUMENT_VERSION_EXISTS")
    assert_error_response(lower, status=422, error_code="LEGAL_DOCUMENT_VERSION_NOT_INCREASING")
    assert version_count() == before


def test_a_draft_counts_for_the_increase_rule(client: TestClient, created: list[UUID]) -> None:
    _, headers = staff_headers(client)
    first = next_version("community_rules")
    major = parse_version(first)[0]
    assert (
        create(
            client, headers, created, document_type="community_rules", version=f"{major}.5"
        ).status_code
        == 201
    )

    response = create(
        client, headers, created, document_type="community_rules", version=f"{major}.4"
    )

    assert_error_response(response, status=422, error_code="LEGAL_DOCUMENT_VERSION_NOT_INCREASING")


def test_staff_list_drafts_by_type_and_status_and_read_one(
    client: TestClient, created: list[UUID]
) -> None:
    _, admin = staff_headers(client)
    assert create(client, admin, created, document_type="organizer_terms").status_code == 201
    _, support = staff_headers(client, "support")

    drafts = client.get(f"{VERSIONS}?document_type=organizer_terms&status=draft", headers=support)
    effective = client.get(
        f"{VERSIONS}?document_type=organizer_terms&sort_key=effective_at&sorting_method=asc",
        headers=support,
    )
    one = client.get(f"{VERSIONS}/{created[0]}", headers=support)

    descending = client.get(
        f"{VERSIONS}?document_type=organizer_terms&sort_key=effective_at&sorting_method=desc",
        headers=support,
    )

    assert drafts.status_code == 200, drafts.text
    assert_matches_contract_schema(drafts.json(), "AdminLegalDocumentVersionPageResponse")
    assert [item["version_id"] for item in drafts.json()["items"]] == [str(created[0])]
    assert drafts.json()["pagination"]["total_items"] == 1
    assert descending.json()["items"][-1]["status"] == "draft"
    # The seeded 1.0 is effective; the draft has no effective_at and sorts last.
    statuses = [item["status"] for item in effective.json()["items"]]
    assert statuses[0] == "effective" and statuses[-1] == "draft"
    assert one.status_code == 200
    assert one.json()["version"]["status"] == "draft"


def test_the_seeded_version_is_read_with_its_texts_in_kk_ru_en(client: TestClient) -> None:
    _, headers = staff_headers(client, "moderator")
    listed = client.get(
        f"{VERSIONS}?document_type=terms_of_service&status=effective", headers=headers
    ).json()["items"]

    response = client.get(f"{VERSIONS}/{listed[0]['version_id']}", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert_matches_contract_schema(body, "AdminLegalDocumentVersionResponse")
    assert [text["language"] for text in body["texts"]] == ["kk", "ru", "en"]
    assert body["version"]["languages"] == ["kk", "ru", "en"]
    assert [text["is_authoritative"] for text in body["texts"]] == [True, True, False]


def test_an_unknown_version_and_an_unknown_sort_key_are_refused(client: TestClient) -> None:
    _, headers = staff_headers(client, "support")

    missing = client.get(f"{VERSIONS}/00000000-0000-4000-8000-000000000001", headers=headers)
    bad_sort = client.get(f"{VERSIONS}?sort_key=version", headers=headers)

    assert_error_response(missing, status=404, error_code="LEGAL_DOCUMENT_NOT_FOUND")
    assert_error_response(bad_sort, status=422, error_code="INVALID_SORT_KEY")


def test_a_version_with_non_ascii_digits_is_refused(
    client: TestClient, created: list[UUID]
) -> None:
    _, headers = staff_headers(client)

    response = create(client, headers, created, version="\u0661.\u0660")

    assert response.status_code == 422


@pytest.mark.parametrize("role", ["moderator", "support"])
def test_read_only_roles_cannot_create(client: TestClient, created: list[UUID], role: str) -> None:
    _, headers = staff_headers(client, role)

    response = create(client, headers, created)

    assert_error_response(response, status=403, error_code="FORBIDDEN")


def test_without_a_staff_token_the_list_is_unauthorized(client: TestClient) -> None:
    response = client.get(VERSIONS)

    assert response.status_code == 401


# Story 6-7: draft texts.


def text_body(title: str = "Title", body: str = "Body") -> dict[str, str]:
    return {"title": title, "summary": "Key terms", "body": body}


def put_text(
    client: TestClient, headers: dict[str, str], version_id: UUID, language: str, **fields: str
) -> httpx.Response:
    return client.put(
        f"{VERSIONS}/{version_id}/texts/{language}", headers=headers, json=text_body(**fields)
    )


def seeded_version_id(client: TestClient, headers: dict[str, str], document_type: str) -> str:
    items = client.get(
        f"{VERSIONS}?document_type={document_type}&status=effective", headers=headers
    ).json()["items"]
    return str(items[0]["version_id"])


def test_an_admin_writes_and_rewrites_draft_texts_audited_without_the_body(
    client: TestClient, created: list[UUID]
) -> None:
    _, headers = staff_headers(client)
    assert create(client, headers, created).status_code == 201
    version_id = created[0]

    kk = put_text(client, headers, version_id, "kk", body="Long secret-free body kk")
    en = put_text(client, headers, version_id, "en")
    rewrite = put_text(client, headers, version_id, "kk", title="New title")

    assert kk.status_code == 200, kk.text
    assert_matches_contract_schema(rewrite.json(), "AdminLegalDocumentVersionResponse")
    assert en.json()["version"]["languages"] == ["kk", "en"]
    texts = {text["language"]: text for text in rewrite.json()["texts"]}
    assert texts["kk"]["title"] == "New title"
    assert texts["kk"]["document_id"] == kk.json()["texts"][0]["document_id"]
    assert texts["kk"]["is_authoritative"] is True and texts["en"]["is_authoritative"] is False
    entries = audit_actions(version_id)
    assert [entry.action for entry in entries] == [
        "legal_documents.version.created",
        "legal_documents.version.text_updated",
        "legal_documents.version.text_updated",
        "legal_documents.version.text_updated",
    ]
    assert entries[1].details == {
        "document_type": "privacy_policy",
        "version": rewrite.json()["version"]["version"],
        "language": "kk",
        "status": "draft",
    }
    assert all("Long secret-free body" not in str(entry.details) for entry in entries)


def test_an_effective_text_is_not_edited_and_an_unknown_version_is_not_found(
    client: TestClient,
) -> None:
    _, headers = staff_headers(client)
    seeded = seeded_version_id(client, headers, "terms_of_service")

    not_draft = put_text(client, headers, UUID(seeded), "ru")
    missing = put_text(client, headers, UUID("00000000-0000-4000-8000-000000000002"), "ru")

    assert_error_response(not_draft, status=409, error_code="LEGAL_DOCUMENT_NOT_DRAFT")
    assert_error_response(missing, status=404, error_code="LEGAL_DOCUMENT_NOT_FOUND")


def test_an_empty_title_and_a_support_writer_are_refused(
    client: TestClient, created: list[UUID]
) -> None:
    _, admin = staff_headers(client)
    _, support = staff_headers(client, "support")
    assert create(client, admin, created).status_code == 201

    empty = put_text(client, admin, created[0], "ru", title="")
    forbidden = put_text(client, support, created[0], "ru")

    assert empty.status_code == 422
    assert_error_response(forbidden, status=403, error_code="FORBIDDEN")


# Story 6-8: announce.


def outbox_events(name: str, aggregate_id: UUID) -> list[OutboxEventModel]:
    async def run(session: AsyncSession) -> list[OutboxEventModel]:
        rows = await session.scalars(
            select(OutboxEventModel).where(
                OutboxEventModel.name == name, OutboxEventModel.aggregate_id == aggregate_id
            )
        )
        return list(rows)

    return run_db_operation(run)


def stored_announced_by(version_id: UUID) -> UUID | None:
    async def run(session: AsyncSession) -> UUID | None:
        return await session.scalar(
            select(LegalDocumentVersionModel.announced_by).where(
                LegalDocumentVersionModel.id == version_id
            )
        )

    return run_db_operation(run)


def draft_with_texts(
    client: TestClient,
    headers: dict[str, str],
    created: list[UUID],
    document_type: str = "privacy_policy",
    languages: tuple[str, ...] = ("kk", "ru"),
    *,
    requires_reconsent: bool = False,
) -> UUID:
    response = create(
        client, headers, created, document_type=document_type, requires_reconsent=requires_reconsent
    )
    assert response.status_code == 201, response.text
    version_id = created[-1]
    for language in languages:
        assert put_text(client, headers, version_id, language).status_code == 200
    return version_id


def announce(
    client: TestClient,
    headers: dict[str, str],
    version_id: UUID,
    *,
    days: float = 11,
    requires_reconsent: bool = True,
) -> httpx.Response:
    effective_at = datetime.now(UTC) + timedelta(days=days)
    return client.post(
        f"{VERSIONS}/{version_id}/announce",
        headers=headers,
        json={"effective_at": effective_at.isoformat(), "requires_reconsent": requires_reconsent},
    )


def test_an_admin_announces_a_draft_emits_published_and_the_public_list_shows_it_upcoming(
    client: TestClient, created: list[UUID]
) -> None:
    staff, headers = staff_headers(client)
    version_id = draft_with_texts(client, headers, created, "moderation_policy")

    response = announce(client, headers, version_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminLegalDocumentVersionResponse")
    summary = body["version"]
    assert summary["status"] == "announced"
    assert summary["requires_reconsent"] is True
    assert summary["announced_at"] is not None
    [event] = outbox_events("legal_documents.document.published", version_id)
    assert event.version == 1
    assert event.payload["version"] == summary["version"]
    assert event.payload["document_type"] == "moderation_policy"
    assert event.payload["requires_reconsent"] is True
    assert set(event.payload) == {
        "version_id",
        "document_type",
        "version",
        "requires_reconsent",
        "announced_at",
        "effective_at",
    }
    assert stored_announced_by(version_id) == staff.user_id
    entries = audit_actions(version_id)
    assert entries[-1].action == "legal_documents.version.announced"
    assert entries[-1].actor_id == staff.user_id
    public = client.get(
        "/v1/legal-documents?document_type=moderation_policy&language=ru",
        headers={"X-Client-Instance": "synthetic-instance-0002"},
    ).json()["items"]
    assert public[0]["upcoming"]["version"] == summary["version"]
    # Announced text is fixed.
    assert_error_response(
        put_text(client, headers, version_id, "ru"),
        status=409,
        error_code="LEGAL_DOCUMENT_NOT_DRAFT",
    )


def test_announce_refusals_follow_the_contract_and_write_nothing(
    client: TestClient, created: list[UUID]
) -> None:
    _, headers = staff_headers(client)
    only_kk = draft_with_texts(client, headers, created, "organizer_terms", ("kk", "en"))
    complete = draft_with_texts(client, headers, created, "community_rules")
    seeded = seeded_version_id(client, headers, "community_rules")

    missing = announce(client, headers, only_kk)
    short = announce(client, headers, complete, days=9.9)
    not_draft = announce(client, headers, UUID(seeded))
    unknown = announce(client, headers, UUID("00000000-0000-4000-8000-000000000003"))

    assert_error_response(missing, status=422, error_code="LEGAL_DOCUMENT_TEXTS_MISSING")
    assert_error_response(short, status=422, error_code="LEGAL_DOCUMENT_NOTICE_TOO_SHORT")
    assert_error_response(not_draft, status=409, error_code="LEGAL_DOCUMENT_NOT_DRAFT")
    assert_error_response(unknown, status=404, error_code="LEGAL_DOCUMENT_NOT_FOUND")
    for version_id in (only_kk, complete):
        assert outbox_events("legal_documents.document.published", version_id) == []
        assert (
            client.get(f"{VERSIONS}/{version_id}", headers=headers).json()["version"]["status"]
            == "draft"
        )


def test_only_one_version_of_a_type_is_announced_at_a_time(
    client: TestClient, created: list[UUID]
) -> None:
    _, headers = staff_headers(client)
    first = draft_with_texts(client, headers, created, "personal_data_consent")
    second = draft_with_texts(client, headers, created, "personal_data_consent")
    assert announce(client, headers, first).status_code == 200

    response = announce(client, headers, second)

    assert_error_response(response, status=409, error_code="LEGAL_DOCUMENT_ALREADY_ANNOUNCED")


def test_a_naive_effective_at_and_a_support_announcer_are_refused(
    client: TestClient, created: list[UUID]
) -> None:
    _, admin = staff_headers(client)
    _, support = staff_headers(client, "support")
    version_id = draft_with_texts(client, admin, created, "consent_c2_location")

    naive = client.post(
        f"{VERSIONS}/{version_id}/announce",
        headers=admin,
        json={"effective_at": "2030-01-01T00:00:00", "requires_reconsent": False},
    )
    forbidden = announce(client, support, version_id)

    assert naive.status_code == 422
    assert_error_response(forbidden, status=403, error_code="FORBIDDEN")


# Story 6-9: publish the first version, producer-consumer with the users subscriber.

C5 = "consent_c5_marketing"


def set_seeded_status(document_type: str, status: str) -> None:
    async def run(session: AsyncSession) -> None:
        await session.execute(
            update(LegalDocumentVersionModel)
            .where(
                LegalDocumentVersionModel.document_type == document_type,
                LegalDocumentVersionModel.version == "1.0",
            )
            .values(status=status, superseded_at=None)
        )
        await session.commit()

    run_db_operation(run)


def remove_outbox_events(aggregate_ids: list[UUID]) -> None:
    async def run(session: AsyncSession) -> None:
        ids = select(OutboxEventModel.outbox_id).where(
            OutboxEventModel.aggregate_id.in_(aggregate_ids)
        )
        for table in ("event_inbox", "outbox_dead_letters"):
            model = OutboxEventModel.metadata.tables[table]
            await session.execute(delete(model).where(model.c.outbox_id.in_(ids)))
        await session.execute(
            delete(OutboxEventModel).where(OutboxEventModel.aggregate_id.in_(aggregate_ids))
        )
        await session.commit()

    run_db_operation(run)


def granted_c5_user() -> UUID:
    user_id = uuid4()

    async def run(session: AsyncSession) -> None:
        session.add(
            UserModel(
                **app_profile_fields(),
                id=user_id,
                role="user",
                status="active",
                authorization_version=1,
                created_at=datetime.now(UTC),
            )
        )
        await session.flush()
        session.add(
            UserConsentRecordModel(
                id=uuid4(),
                user_id=user_id,
                consent_type="c5",
                granted=True,
                documents=[{"document_type": C5, "version": "1.0"}],
                method="settings",
                recorded_at=datetime.now(UTC) - timedelta(days=1),
            )
        )
        await session.commit()

    run_db_operation(run)
    return user_id


def c5_methods(user_id: UUID) -> list[tuple[bool, str]]:
    async def run(session: AsyncSession) -> list[tuple[bool, str]]:
        rows = await session.execute(
            select(UserConsentRecordModel.granted, UserConsentRecordModel.method)
            .where(
                UserConsentRecordModel.user_id == user_id,
                UserConsentRecordModel.consent_type == "c5",
            )
            .order_by(UserConsentRecordModel.recorded_at)
        )
        return [(granted, method) for granted, method in rows]

    return run_db_operation(run)


def remove_user(user_id: UUID) -> None:
    async def run(session: AsyncSession) -> None:
        await session.execute(
            delete(UserConsentRecordModel).where(UserConsentRecordModel.user_id == user_id)
        )
        await session.execute(delete(UserModel).where(UserModel.id == user_id))
        await session.commit()

    remove_outbox_events([user_id])
    run_db_operation(run)


def publish(client: TestClient, headers: dict[str, str], version_id: UUID) -> httpx.Response:
    return client.post(f"{VERSIONS}/{version_id}/publish", headers=headers)


def test_the_first_c5_version_published_through_the_api_resets_granted_c5_consents(
    client: TestClient,
    created: list[UUID],
    integration_settings: Any,
) -> None:
    staff, headers = staff_headers(client)
    # A type without an effective version: the seeded 1.0 is set aside for the test.
    set_seeded_status(C5, "superseded")
    user_id = granted_c5_user()
    try:
        version_id = draft_with_texts(client, headers, created, C5, requires_reconsent=True)

        response = publish(client, headers, version_id)

        assert response.status_code == 200, response.text
        body = response.json()
        assert_matches_contract_schema(body, "AdminLegalDocumentVersionResponse")
        assert body["version"]["status"] == "effective"
        assert body["version"]["effective_at"] is not None
        [event] = outbox_events("legal_documents.document.took_effect", version_id)
        assert event.payload["superseded_version"] is None
        assert event.payload["requires_reconsent"] is True
        assert audit_actions(version_id)[-1].action == "legal_documents.version.published"
        assert audit_actions(version_id)[-1].actor_id == staff.user_id

        async def consume() -> None:
            async with OutboxHarness(
                integration_settings,
                events=build_event_registry(),
                subscribers=build_subscribers(),
                jobs=build_module_jobs(),
            ) as harness:
                await harness.run_until_idle()
                assert await harness.count("outbox_dead_letters") == 0

        asyncio.run(consume())
        methods = c5_methods(user_id)
        assert methods[-1] == (False, "text_changed")
    finally:
        if created:
            remove_outbox_events(created)
            remove_versions(*created)
            created.clear()
        remove_user(user_id)
        set_seeded_status(C5, "effective")


def test_a_type_with_an_effective_version_must_announce_and_texts_are_required(
    client: TestClient, created: list[UUID]
) -> None:
    _, headers = staff_headers(client)
    with_effective = draft_with_texts(client, headers, created, "terms_of_service")
    seeded = seeded_version_id(client, headers, "terms_of_service")

    not_first = publish(client, headers, with_effective)
    not_draft = publish(client, headers, UUID(seeded))

    assert_error_response(not_first, status=409, error_code="LEGAL_DOCUMENT_NOT_FIRST_VERSION")
    assert_error_response(not_draft, status=409, error_code="LEGAL_DOCUMENT_NOT_DRAFT")
    assert outbox_events("legal_documents.document.took_effect", with_effective) == []

    set_seeded_status("consent_c2_location", "superseded")
    try:
        only_ru = draft_with_texts(client, headers, created, "consent_c2_location", ("ru",))
        missing = publish(client, headers, only_ru)
        assert_error_response(missing, status=422, error_code="LEGAL_DOCUMENT_TEXTS_MISSING")
    finally:
        set_seeded_status("consent_c2_location", "effective")


def test_a_moderator_cannot_publish(client: TestClient, created: list[UUID]) -> None:
    _, admin = staff_headers(client)
    _, moderator = staff_headers(client, "moderator")
    version_id = draft_with_texts(client, admin, created, "organizer_terms")

    response = publish(client, moderator, version_id)

    assert_error_response(response, status=403, error_code="FORBIDDEN")
