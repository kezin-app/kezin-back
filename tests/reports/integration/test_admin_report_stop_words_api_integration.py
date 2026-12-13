"""The admin stop-word list over HTTP and PostgreSQL (story 10-20; BRQ-04 S5, R11, A15, 4.7
stopword; BRQ-13 R3, R6)."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.text_screening import ScreenedText, ScreeningVerdict
from app.common.pagination.schemas import SortingMethod
from app.core import dependencies
from app.core.outbox.models import OutboxEventModel
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.reports.domain.entities import StopWordFilter
from app.modules.reports.domain.enums import StopWordLanguage, StopWordSeverity
from app.modules.reports.domain.exceptions import AdminReportStopWordDuplicateError
from app.modules.reports.domain.rules.stop_words import SYSTEM_SEED_STAFF_ID
from app.modules.reports.infrastructure.integrations.memory_stop_word_cache import (
    MemoryStopWordCache,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import StopWordModel
from app.modules.reports.infrastructure.persistence.sqlalchemy_stop_word_repository import (
    SqlAlchemyStopWordRepository,
)
from app.modules.reports.public.text_screening_service import ReportsTextScreeningService
from tests.auth.staff_harness import Staff
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.reports.integration.reports_support import archive_stop_word, seed_stop_word

pytestmark = pytest.mark.integration

WORDS = "/v1/admin/reports/stop-words"


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch: pytest.MonkeyPatch) -> MemoryStopWordCache:
    cache = MemoryStopWordCache()
    monkeypatch.setattr(dependencies, "_STOP_WORD_CACHE", cache)
    return cache


def _headers(client: TestClient, staff: Staff) -> dict[str, str]:
    response = staff.sign_in(client)
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def _marker() -> str:
    # Letters only: a digit next to the marker would still be one word for the matcher.
    return "".join(chr(ord("a") + int(c, 16) % 26) for c in uuid4().hex[:10])


def _events(word_id: UUID) -> list[dict[str, Any]]:
    async def read(session: AsyncSession) -> list[dict[str, Any]]:
        rows = await session.execute(
            select(OutboxEventModel.name, OutboxEventModel.payload)
            .where(OutboxEventModel.aggregate_id == word_id)
            .order_by(OutboxEventModel.aggregate_seq)
        )
        return [{"name": name, **payload} for name, payload in rows.all()]

    return run_db_operation(read)


def _audits(word_id: UUID) -> list[tuple[str, str | None, dict[str, Any]]]:
    async def read(session: AsyncSession) -> list[tuple[str, str | None, dict[str, Any]]]:
        rows = await session.execute(
            select(
                AuditActionEntryModel.action,
                AuditActionEntryModel.reason,
                AuditActionEntryModel.details,
            )
            .where(AuditActionEntryModel.object_id == word_id)
            .order_by(AuditActionEntryModel.seq)
        )
        return [(action, reason, details) for action, reason, details in rows.all()]

    return run_db_operation(read)


def _row(word_id: UUID) -> StopWordModel:
    async def read(session: AsyncSession) -> StopWordModel:
        return (
            await session.execute(select(StopWordModel).where(StopWordModel.id == word_id))
        ).scalar_one()

    return run_db_operation(read)


def _screen(cache: MemoryStopWordCache, text: str) -> ScreeningVerdict:
    async def run(session: AsyncSession) -> ScreeningVerdict:
        service = ReportsTextScreeningService(session, SqlAlchemyStopWordRepository, cache)
        return (await service.screen([ScreenedText("title", text)])).verdict

    return run_db_operation(run)


def test_a_moderator_adds_tunes_and_archives_a_term_and_screening_follows_at_once(
    integration_client: TestClient, fresh_cache: MemoryStopWordCache
) -> None:
    marker = _marker()
    moderator = Staff("moderator")
    headers = _headers(integration_client, moderator)
    assert _screen(fresh_cache, f"встреча {marker}") is ScreeningVerdict.PASS

    created = integration_client.post(
        WORDS,
        json={"term": f"  Знакомства {marker.upper()}  ", "language": "ru", "severity": "clear"},
        headers=headers,
    )

    assert created.status_code == 201, created.text
    body = created.json()
    word_id = UUID(body["stop_word_id"])
    assert (body["term"], body["language"], body["severity"], body["state"]) == (
        f"Знакомства {marker.upper()}",
        "ru",
        "clear",
        "active",
    )
    assert body["added_by"]["user_id"] == str(moderator.user_id)
    assert body["added_by"]["role"] == "moderator"
    assert (body["updated_by"], body["updated_at"], body["archived_at"]) == (None, None, None)
    assert _row(word_id).normalized_term == f"знакомства {marker}"
    # The writer process dropped its list: the new term screens without waiting 30 s.
    assert _screen(fresh_cache, f"Ищу ЗНАКОМСТВА  {marker}") is ScreeningVerdict.CLEAR

    updated = integration_client.patch(
        f"{WORDS}/{word_id}",
        json={"severity": "ambiguous", "reason": "Legitimate club events matched it"},
        headers=headers,
    )

    assert updated.status_code == 200, updated.text
    assert updated.json()["severity"] == "ambiguous"
    assert updated.json()["updated_by"]["user_id"] == str(moderator.user_id)
    assert updated.json()["updated_at"] is not None
    assert _screen(fresh_cache, f"знакомства {marker}") is ScreeningVerdict.AMBIGUOUS

    archived = integration_client.post(
        f"{WORDS}/{word_id}/archive",
        json={"reason": "No longer needed for P19"},
        headers=headers,
    )

    assert archived.status_code == 200, archived.text
    assert archived.json()["state"] == "archived"
    assert archived.json()["archived_at"] is not None
    assert _screen(fresh_cache, f"знакомства {marker}") is ScreeningVerdict.PASS

    events = _events(word_id)
    assert [(e["name"], e["change"], e["severity"]) for e in events] == [
        ("reports.stop_word.changed", "added", "clear"),
        ("reports.stop_word.changed", "updated", "ambiguous"),
        ("reports.stop_word.changed", "archived", "ambiguous"),
    ]
    assert {e["actor_staff_id"] for e in events} == {str(moderator.user_id)}
    audits = _audits(word_id)
    assert [(action, reason) for action, reason, _ in audits] == [
        ("reports.stop_word.create", None),
        ("reports.stop_word.update", "Legitimate club events matched it"),
        ("reports.stop_word.archive", "No longer needed for P19"),
    ]
    term = f"Знакомства {marker.upper()}"
    assert [details for _, _, details in audits] == [
        {"term": term, "language": "ru", "severity": "clear"},
        {
            "language": "ru",
            "term_before": term,
            "term": term,
            "severity_before": "clear",
            "severity": "ambiguous",
        },
        {"term": term, "language": "ru", "severity": "ambiguous"},
    ]


def test_the_term_length_limit_applies_after_trimming(
    integration_client: TestClient, fresh_cache: MemoryStopWordCache
) -> None:
    marker = _marker()
    headers = _headers(integration_client, Staff("moderator"))
    term = marker + "x" * (100 - len(marker))

    created = integration_client.post(
        WORDS,
        json={"term": f"  {term}  ", "language": "en", "severity": "clear"},
        headers=headers,
    )
    too_long = integration_client.post(
        WORDS,
        json={"term": term + "y", "language": "en", "severity": "clear"},
        headers=headers,
    )

    assert created.status_code == 201, created.text
    assert created.json()["term"] == term
    assert too_long.status_code == 422


def test_a_renamed_term_screens_by_its_new_text_only(
    integration_client: TestClient, fresh_cache: MemoryStopWordCache
) -> None:
    marker = _marker()
    headers = _headers(integration_client, Staff("moderator"))
    created = integration_client.post(
        WORDS,
        json={"term": f"old{marker}", "language": "en", "severity": "clear"},
        headers=headers,
    )
    word_id = UUID(created.json()["stop_word_id"])
    assert _screen(fresh_cache, f"an old{marker} text") is ScreeningVerdict.CLEAR

    renamed = integration_client.patch(
        f"{WORDS}/{word_id}", json={"term": f"New {marker}"}, headers=headers
    )

    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["term"], _row(word_id).normalized_term) == (
        f"New {marker}",
        f"new {marker}",
    )
    assert _screen(fresh_cache, f"an old{marker} text") is ScreeningVerdict.PASS
    assert _screen(fresh_cache, f"a NEW {marker} text") is ScreeningVerdict.CLEAR
    (_, _, details) = _audits(word_id)[1]
    assert (details["term_before"], details["term"]) == (f"old{marker}", f"New {marker}")


def test_the_unique_index_turns_a_racing_twin_into_a_duplicate_error() -> None:
    marker = _marker()
    staff_id = uuid4()
    seed_stop_word(f"twin {marker}", language="en", added_by=staff_id)

    async def race(session: AsyncSession) -> int:
        words = SqlAlchemyStopWordRepository(session)
        with pytest.raises(AdminReportStopWordDuplicateError):
            await words.add(
                term=f"TWIN {marker}",
                normalized_term=f"twin {marker}",
                language=StopWordLanguage.EN,
                severity=StopWordSeverity.CLEAR,
                staff_id=staff_id,
                now=datetime.now(UTC),
            )
        # The savepoint kept the transaction usable.
        page, total = await words.list_page(
            StopWordFilter(archived=False, query=marker, language=None, severity=None),
            offset=0,
            limit=10,
            sort_key="term",
            sorting_method=SortingMethod.ASC,
        )
        await session.rollback()
        return total

    assert run_db_operation(race) == 1


def test_the_list_filters_sorts_and_separates_archived_terms(
    integration_client: TestClient,
) -> None:
    marker = _marker()
    support = Staff("support")
    headers = _headers(integration_client, support)
    first = seed_stop_word(f"b{marker}", added_by=support.user_id)
    second = seed_stop_word(
        f"a{marker}", severity="ambiguous", language="en", added_by=support.user_id
    )
    gone = seed_stop_word(f"c{marker}", language="kk", added_by=support.user_id)
    archive_stop_word(gone)

    listed = integration_client.get(WORDS, params={"q": marker.upper()}, headers=headers)
    assert listed.status_code == 200, listed.text
    assert [item["stop_word_id"] for item in listed.json()["items"]] == [str(second), str(first)]
    assert listed.json()["pagination"]["total_items"] == 2

    descending = integration_client.get(
        WORDS, params={"q": marker, "sorting_method": "desc"}, headers=headers
    )
    assert descending.status_code == 200, descending.text
    assert [item["stop_word_id"] for item in descending.json()["items"]] == [
        str(first),
        str(second),
    ]

    by_language = integration_client.get(
        WORDS, params={"q": marker, "language": "en", "severity": "ambiguous"}, headers=headers
    )
    assert by_language.status_code == 200, by_language.text
    assert [item["stop_word_id"] for item in by_language.json()["items"]] == [str(second)]

    archived = integration_client.get(
        WORDS, params={"q": marker, "state": "archived", "sort_key": "updated_at"}, headers=headers
    )
    assert [(item["stop_word_id"], item["state"]) for item in archived.json()["items"]] == [
        (str(gone), "archived")
    ]

    # `updated_at` falls back to `added_at` for a term never edited; `added_at` is insertion.
    async def stamp(session: AsyncSession) -> None:
        rows = {
            row.id: row
            for row in (
                await session.execute(
                    select(StopWordModel).where(StopWordModel.id.in_([first, second]))
                )
            ).scalars()
        }
        rows[first].added_at = datetime(2026, 1, 1, tzinfo=UTC)
        rows[first].updated_at = datetime(2026, 3, 1, tzinfo=UTC)
        rows[second].added_at = datetime(2026, 2, 1, tzinfo=UTC)
        await session.commit()

    run_db_operation(stamp)
    for sort_key, expected in (("updated_at", [second, first]), ("added_at", [first, second])):
        ordered = integration_client.get(
            WORDS, params={"q": marker, "sort_key": sort_key}, headers=headers
        )
        assert ordered.status_code == 200, ordered.text
        assert [item["stop_word_id"] for item in ordered.json()["items"]] == [
            str(word) for word in expected
        ]

    blank = integration_client.get(WORDS, params={"q": "   "}, headers=headers)
    assert blank.status_code == 200, blank.text
    assert blank.json()["items"] == []

    bad_sort = integration_client.get(WORDS, params={"sort_key": "severity"}, headers=headers)
    assert_error_response(bad_sort, status=422, error_code="INVALID_SORT_KEY")


def test_duplicates_are_refused_among_active_terms_of_the_same_language(
    integration_client: TestClient,
) -> None:
    marker = _marker()
    admin = Staff("admin")
    headers = _headers(integration_client, admin)
    existing = seed_stop_word(f"ёлка {marker}", added_by=admin.user_id)
    other = seed_stop_word(f"свидание {marker}", added_by=admin.user_id)
    retired = seed_stop_word(f"встреча {marker}", added_by=admin.user_id)
    archive_stop_word(retired)

    twin = integration_client.post(
        WORDS,
        json={"term": f"ЕЛКА   {marker}", "language": "ru", "severity": "ambiguous"},
        headers=headers,
    )
    assert_error_response(twin, status=409, error_code="ADMIN_REPORT_STOP_WORD_DUPLICATE")

    other_language = integration_client.post(
        WORDS,
        json={"term": f"елка {marker}", "language": "kk", "severity": "clear"},
        headers=headers,
    )
    assert other_language.status_code == 201, other_language.text

    revived = integration_client.post(
        WORDS,
        json={"term": f"Встреча {marker}", "language": "ru", "severity": "clear"},
        headers=headers,
    )
    assert revived.status_code == 201, revived.text

    renamed_onto_twin = integration_client.patch(
        f"{WORDS}/{other}", json={"term": f"Ёлка {marker}"}, headers=headers
    )
    assert_error_response(
        renamed_onto_twin, status=409, error_code="ADMIN_REPORT_STOP_WORD_DUPLICATE"
    )
    assert _events(other) == [] and _audits(other) == []

    respelled = integration_client.patch(
        f"{WORDS}/{existing}", json={"term": f"ЁЛКА {marker}"}, headers=headers
    )
    # Only the displayed spelling changes; the normalized term is the same row's own.
    assert respelled.status_code == 200, respelled.text
    assert respelled.json()["term"] == f"ЁЛКА {marker}"


def test_edits_of_missing_or_archived_terms_and_empty_edits_are_refused(
    integration_client: TestClient,
) -> None:
    marker = _marker()
    headers = _headers(integration_client, Staff("moderator"))
    word = seed_stop_word(f"term{marker}")
    archived = seed_stop_word(f"old{marker}")
    archive_stop_word(archived)
    reason = {"reason": "Not needed anymore"}

    missing = integration_client.patch(
        f"{WORDS}/{uuid4()}", json={"severity": "ambiguous"}, headers=headers
    )
    assert_error_response(missing, status=404, error_code="ADMIN_REPORT_STOP_WORD_NOT_FOUND")
    missing_archive = integration_client.post(
        f"{WORDS}/{uuid4()}/archive", json=reason, headers=headers
    )
    assert_error_response(
        missing_archive, status=404, error_code="ADMIN_REPORT_STOP_WORD_NOT_FOUND"
    )

    edit_archived = integration_client.patch(
        f"{WORDS}/{archived}", json={"severity": "ambiguous"}, headers=headers
    )
    assert_error_response(edit_archived, status=409, error_code="ADMIN_REPORT_STOP_WORD_ARCHIVED")
    archive_again = integration_client.post(
        f"{WORDS}/{archived}/archive", json=reason, headers=headers
    )
    assert_error_response(archive_again, status=409, error_code="ADMIN_REPORT_STOP_WORD_ARCHIVED")

    reason_only = integration_client.patch(
        f"{WORDS}/{word}", json={"reason": "Only a reason here"}, headers=headers
    )
    assert_error_response(reason_only, status=422, error_code="VALIDATION_FAILED")
    empty = integration_client.patch(f"{WORDS}/{word}", json={}, headers=headers)
    assert_error_response(empty, status=422, error_code="VALIDATION_FAILED")
    blank_term = integration_client.post(
        WORDS, json={"term": "   ", "language": "ru", "severity": "clear"}, headers=headers
    )
    assert_error_response(blank_term, status=422, error_code="VALIDATION_FAILED")
    short_reason = integration_client.post(
        f"{WORDS}/{word}/archive", json={"reason": "no"}, headers=headers
    )
    assert_error_response(short_reason, status=422, error_code="VALIDATION_FAILED")
    assert _row(word).archived_at is None
    assert _events(word) == [] and _audits(word) == []


def test_an_edit_with_the_stored_values_writes_nothing(integration_client: TestClient) -> None:
    marker = _marker()
    moderator = Staff("moderator")
    headers = _headers(integration_client, moderator)
    created = integration_client.post(
        WORDS,
        json={"term": f"same{marker}", "language": "en", "severity": "clear"},
        headers=headers,
    )
    word_id = UUID(created.json()["stop_word_id"])

    unchanged = integration_client.patch(
        f"{WORDS}/{word_id}",
        json={"term": f"same{marker}", "severity": "clear"},
        headers=headers,
    )

    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["updated_at"] is None
    assert [e["change"] for e in _events(word_id)] == ["added"]
    assert [action for action, _, _ in _audits(word_id)] == ["reports.stop_word.create"]


def test_support_reads_the_list_but_cannot_change_it(integration_client: TestClient) -> None:
    marker = _marker()
    word = seed_stop_word(f"term{marker}")
    headers = _headers(integration_client, Staff("support"))

    create = integration_client.post(
        WORDS, json={"term": f"x{marker}", "language": "en", "severity": "clear"}, headers=headers
    )
    update = integration_client.patch(
        f"{WORDS}/{word}", json={"severity": "ambiguous"}, headers=headers
    )
    archive = integration_client.post(
        f"{WORDS}/{word}/archive", json={"reason": "Not needed anymore"}, headers=headers
    )

    for response in (create, update, archive):
        assert_error_response(response, status=403, error_code="FORBIDDEN")
    assert _row(word).severity == "clear" and _row(word).archived_at is None


def test_a_seeded_term_is_listed_as_added_by_kezin(integration_client: TestClient) -> None:
    marker = _marker()
    headers = _headers(integration_client, Staff("moderator"))
    seed_stop_word(marker, language="en", added_by=SYSTEM_SEED_STAFF_ID)

    listed = integration_client.get(WORDS, params={"q": marker}, headers=headers)

    assert listed.status_code == 200, listed.text
    (item,) = listed.json()["items"]
    assert item["added_by"] == {
        "user_id": str(SYSTEM_SEED_STAFF_ID),
        "display_name": "Kezin",
        "role": "super_admin",
    }
