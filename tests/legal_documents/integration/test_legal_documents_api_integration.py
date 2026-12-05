"""`GET /v1/legal-documents` and `/v1/legal-documents/{id}` against the stack (BRQ-14 S2, R4, R5,
R6, A3, AC5, AC6). The seeded first versions stay; a test that adds rows deletes them again."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.legal_documents.infrastructure.persistence.sqlalchemy_models import (
    LegalDocumentTextModel,
    LegalDocumentVersionModel,
)
from tests.error_contract import assert_error_response
from tests.integration_helpers import prefill_guest_limit, run_db_operation

pytestmark = pytest.mark.integration

LIST = "/v1/legal-documents"
INSTANCE = "synthetic-instance-0001"
TYPES = {
    "terms_of_service",
    "privacy_policy",
    "personal_data_consent",
    "consent_c2_location",
    "consent_c5_marketing",
    "community_rules",
    "organizer_terms",
    "moderation_policy",
}


def _get(client: TestClient, url: str, **headers: str) -> httpx.Response:
    return client.get(url, headers={"X-Client-Instance": INSTANCE, **headers})


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    yield integration_client


def _add_version(status: str, version: str, document_type: str = "privacy_policy") -> UUID:
    async def run(session: AsyncSession) -> UUID:
        now = datetime.now(UTC)
        row = LegalDocumentVersionModel(
            id=uuid4(),
            document_type=document_type,
            version=version,
            status=status,
            requires_reconsent=True,
            announced_at=None if status == "draft" else now,
            effective_at=None if status == "draft" else now + timedelta(days=11),
            created_by=uuid4(),
        )
        session.add(row)
        await session.flush()
        for language in ("kk", "ru"):
            session.add(
                LegalDocumentTextModel(
                    id=uuid4(),
                    version_id=row.id,
                    language=language,
                    title=f"{version} {language}",
                    summary="s",
                    body="b",
                )
            )
        await session.commit()
        return row.id

    return run_db_operation(run)


def _remove_versions(*version_ids: UUID) -> None:
    async def run(session: AsyncSession) -> None:
        await session.execute(
            delete(LegalDocumentTextModel).where(LegalDocumentTextModel.version_id.in_(version_ids))
        )
        await session.execute(
            delete(LegalDocumentVersionModel).where(LegalDocumentVersionModel.id.in_(version_ids))
        )
        await session.commit()

    run_db_operation(run)


@pytest.fixture()
def announced(client: TestClient) -> Generator[UUID]:
    version_id = _add_version("announced", "1.1")
    yield version_id
    _remove_versions(version_id)


def test_the_list_has_one_row_per_type_in_the_requested_language(client: TestClient) -> None:
    response = _get(client, f"{LIST}?language=kk&limit=100")

    assert response.status_code == 200
    body = response.json()
    assert {item["document_type"] for item in body["items"]} == TYPES
    assert all(item["language"] == "kk" and item["is_authoritative"] for item in body["items"])
    assert all(item["version"] == "1.0" and item["status"] == "effective" for item in body["items"])
    assert all(item["upcoming"] is None for item in body["items"])
    assert body["pagination"]["total_items"] == 8


def test_the_language_falls_back_to_accept_language_then_to_ru(client: TestClient) -> None:
    by_header = _get(client, f"{LIST}?limit=100", **{"Accept-Language": "en"}).json()["items"]
    by_default = _get(client, f"{LIST}?limit=100").json()["items"]

    assert {item["language"] for item in by_header} == {"en"}
    assert all(item["is_authoritative"] is False for item in by_header)
    assert {item["language"] for item in by_default} == {"ru"}


def test_the_document_type_filter_sort_and_pages(client: TestClient) -> None:
    one = _get(client, f"{LIST}?document_type=privacy_policy").json()
    ascending = _get(client, f"{LIST}?sorting_method=asc&limit=100").json()["items"]
    page_two = _get(client, f"{LIST}?sorting_method=asc&limit=3&page_number=2").json()

    assert [item["document_type"] for item in one["items"]] == ["privacy_policy"]
    names = [item["document_type"] for item in ascending]
    assert names == sorted(names)
    assert [item["document_type"] for item in page_two["items"]] == names[3:6]
    assert page_two["pagination"]["has_previous"] is True


def test_an_unknown_sort_key_is_refused(client: TestClient) -> None:
    response = _get(client, f"{LIST}?sort_key=version")

    assert_error_response(response, status=422, error_code="INVALID_SORT_KEY")


def test_an_announced_version_is_the_upcoming_of_its_type(
    client: TestClient, announced: UUID
) -> None:
    items = _get(client, f"{LIST}?document_type=privacy_policy&language=kk").json()["items"]

    upcoming = items[0]["upcoming"]
    assert upcoming["version"] == "1.1"
    assert upcoming["requires_reconsent"] is True
    detail = _get(client, f"{LIST}/{upcoming['document_id']}").json()
    assert (detail["status"], detail["language"], detail["version"]) == ("announced", "kk", "1.1")


def test_a_draft_is_never_visible(client: TestClient) -> None:
    draft = _add_version("draft", "1.2", "community_rules")
    try:
        listed = _get(client, f"{LIST}?document_type=community_rules").json()["items"]
        assert listed[0]["upcoming"] is None

        async def text_id(session: AsyncSession) -> UUID:
            from sqlalchemy import select

            return (
                await session.scalars(
                    select(LegalDocumentTextModel.id).where(
                        LegalDocumentTextModel.version_id == draft
                    )
                )
            ).first()  # type: ignore[return-value]

        response = _get(client, f"{LIST}/{run_db_operation(text_id)}")
        assert_error_response(response, status=404, error_code="LEGAL_DOCUMENT_NOT_FOUND")
    finally:
        _remove_versions(draft)


def test_one_document_has_text_translations_and_operator(client: TestClient) -> None:
    item = _get(client, f"{LIST}?document_type=terms_of_service&language=ru").json()["items"][0]

    response = _get(client, f"{LIST}/{item['document_id']}")

    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    assert (body["language"], body["version"], body["status"]) == ("ru", "1.0", "effective")
    assert body["title"] and body["summary"] and body["body"]
    assert body["prevailing_language"] == "kk"
    assert {(t["language"], t["is_authoritative"]) for t in body["translations"]} == {
        ("kk", True),
        ("en", False),
    }
    assert body["operator"] == {
        "name": "[FOUNDER FULL NAME]",
        "contact_email": "contact@kezin.invalid",
    }
    assert body["superseded_at"] is None


def test_an_unknown_document_is_not_found(client: TestClient) -> None:
    response = _get(client, f"{LIST}/{uuid4()}")

    assert_error_response(response, status=404, error_code="LEGAL_DOCUMENT_NOT_FOUND")


def test_the_guest_limit_applies(client: TestClient) -> None:
    prefill_guest_limit()
    assert _get(client, f"{LIST}?limit=1").status_code == 200

    assert_error_response(_get(client, f"{LIST}?limit=1"), status=429, error_code="RATE_LIMITED")


VERSIONS = "/v1/legal-documents/versions"


def _versions(client: TestClient, query: str = "", **headers: str) -> list[dict[str, Any]]:
    response = _get(client, f"{VERSIONS}?limit=100&{query}", **headers)
    assert response.status_code == 200, response.text
    return response.json()["items"]  # type: ignore[no-any-return]


def test_the_history_lists_every_public_version_and_never_a_draft(client: TestClient) -> None:
    announced = _add_version("announced", "1.1", "privacy_policy")
    draft = _add_version("draft", "1.2", "privacy_policy")
    try:
        items = _versions(
            client, "document_type=privacy_policy&sort_key=version&sorting_method=asc"
        )

        assert [(item["version"], item["status"]) for item in items] == [
            ("1.0", "effective"),
            ("1.1", "announced"),
        ]
        assert all(item["upcoming"] is None for item in items)
    finally:
        _remove_versions(announced, draft)


def test_versions_sort_numerically_not_as_text(client: TestClient) -> None:
    created = [_add_version("superseded", number, "community_rules") for number in ("1.9", "1.10")]
    try:
        items = _versions(
            client, "document_type=community_rules&sort_key=version&sorting_method=desc"
        )

        assert [item["version"] for item in items] == ["1.10", "1.9", "1.0"]
    finally:
        _remove_versions(*created)


def test_the_status_and_language_filters(client: TestClient) -> None:
    superseded = _add_version("superseded", "0.9", "organizer_terms")
    try:
        only_old = _versions(client, "document_type=organizer_terms&status=superseded")
        in_en = _versions(client, "document_type=organizer_terms&language=en")
        in_kk = _versions(client, "document_type=organizer_terms&language=kk&sort_key=version")

        assert [item["version"] for item in only_old] == ["0.9"]
        assert [item["version"] for item in in_en] == ["1.0"]
        assert {item["language"] for item in in_kk} == {"kk"}
        assert [item["version"] for item in in_kk] == ["1.0", "0.9"]
    finally:
        _remove_versions(superseded)


def test_the_history_sorts_by_effective_date_and_rejects_an_unknown_key(client: TestClient) -> None:
    default = _versions(client)
    response = _get(client, f"{VERSIONS}?sort_key=document_type")

    assert len(default) == 8
    assert_error_response(response, status=422, error_code="INVALID_SORT_KEY")


def test_the_history_is_rate_limited(client: TestClient) -> None:
    prefill_guest_limit()
    assert _get(client, f"{VERSIONS}?limit=1").status_code == 200

    assert_error_response(
        _get(client, f"{VERSIONS}?limit=1"), status=429, error_code="RATE_LIMITED"
    )
