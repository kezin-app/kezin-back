"""`GET /v1/feed/search` through the real app and PostgreSQL. The selection, filters and block
rules are the feed's (`test_feed_api_integration.py`); these tests cover what search adds: the
text match, its order and the too-short refusal. Every test filters by a category of its own so
rows left by other tests never reach an assertion."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.modules.events.domain.enums import EventState, EventType
from tests.error_contract import assert_error_response
from tests.events.integration.test_feed_api_integration import (
    COUNT,
    _add_category,
    _event,
    _get,
    _ids,
)
from tests.events.read_side_support import Fakes
from tests.integration_helpers import AuthenticatedUser, create_authenticated_user

pytestmark = pytest.mark.integration

SEARCH = "/v1/feed/search"
DESCRIPTION = "A long enough description of the evening, nothing special about it."


@pytest.fixture()
def category(category_id: UUID) -> UUID:
    return category_id


def _search(client: TestClient, q: str, category: UUID, **params: Any) -> Any:
    return _get(client, SEARCH, q=q, category_ids=str(category), **params)


def test_a_text_shorter_than_two_characters_is_refused_even_when_padded_with_spaces(
    integration_client: TestClient, category: UUID, fakes: Fakes
) -> None:
    for text in ("a", "  a  ", "   "):
        assert_error_response(
            _search(integration_client, text, category),
            status=422,
            error_code="SEARCH_QUERY_TOO_SHORT",
        )


@pytest.mark.parametrize(
    ("title", "query"),
    [
        ("Шахматы в парке", "ШАХМАТЫ"),
        ("Қазақ тілі клубы", "қазақ ТІЛІ"),
        ("Board games night", "BOARD Games"),
    ],
)
def test_the_match_ignores_case_in_russian_kazakh_and_english(
    integration_client: TestClient, category: UUID, fakes: Fakes, title: str, query: str
) -> None:
    match = _event(category, title=title)
    _event(category, title="Something else entirely")

    assert _ids(_search(integration_client, query, category)) == [str(match.id)]


def test_the_text_is_found_in_the_description_and_percent_and_underscore_are_literal(
    integration_client: TestClient, category: UUID, fakes: Fakes
) -> None:
    in_description = _event(category, description="We play chess_club rules, bring a board.")
    _event(category, description="We play chess club rules, bring a board.")
    _event(category, title="Fifty percent off", description=DESCRIPTION)

    assert _ids(_search(integration_client, "chess_club", category)) == [str(in_description.id)]
    assert _ids(_search(integration_client, "100%", category)) == []


def test_private_unlisted_and_finished_events_never_match(
    integration_client: TestClient, category: UUID, fakes: Fakes
) -> None:
    listed = _event(category, title="Quiz night")
    _event(category, title="Quiz night private", audience=EventType.PRIVATE)
    _event(category, title="Quiz night hidden", state=EventState.HIDDEN)
    _event(category, title="Quiz night cancelled", state=EventState.CANCELLED)
    _event(
        category,
        title="Quiz night yesterday",
        start_at=datetime.now(UTC) - timedelta(hours=2),
    )

    response = _search(integration_client, "quiz", category)

    assert _ids(response) == [str(listed.id)]
    assert response.json()["pagination"]["total_items"] == 1


def test_a_search_hides_the_events_of_a_user_who_blocked_the_viewer(
    integration_client: TestClient,
    integration_settings: Any,
    category: UUID,
    fakes: Fakes,
) -> None:
    viewer: AuthenticatedUser = create_authenticated_user(integration_client, integration_settings)
    blocker, blocked = uuid4(), uuid4()
    fakes.blocks.pairs |= {(blocker, viewer.id), (viewer.id, blocked)}
    _event(category, title="Quiz of the blocker", organizer_id=blocker)
    visible = _event(category, title="Quiz of the blocked", organizer_id=blocked)

    response = _get(integration_client, SEARCH, user=viewer, q="quiz", category_ids=str(category))

    assert _ids(response) == [str(visible.id)]


def test_relevance_puts_title_matches_first_then_start_and_start_at_ignores_the_title(
    integration_client: TestClient, category: UUID, fakes: Fakes
) -> None:
    base = datetime.now(UTC) + timedelta(days=15)
    description_early = _event(
        category,
        title="Evening games",
        description="Chess for everybody, " + DESCRIPTION,
        start_at=base,
    )
    title_late = _event(
        category, title="Chess club", description=DESCRIPTION, start_at=base + timedelta(hours=2)
    )
    title_early = _event(
        category, title="Chess duel", description=DESCRIPTION, start_at=base + timedelta(hours=1)
    )

    by_relevance = _ids(_search(integration_client, "chess", category))
    by_start = _ids(_search(integration_client, "chess", category, sort_key="start_at"))

    assert by_relevance == [str(title_early.id), str(title_late.id), str(description_early.id)]
    assert by_start == [str(description_early.id), str(title_early.id), str(title_late.id)]


def test_the_search_filters_and_the_count_of_the_same_text_agree_with_the_total(
    integration_client: TestClient, category: UUID, fakes: Fakes
) -> None:
    other = _add_category("Hiking")
    _event(category, title="Quiz one", languages=["kk"])
    _event(category, title="Quiz two", languages=["ru"])
    _event(other, title="Quiz three", languages=["kk"])
    params = {"category_ids": [str(category), str(other)], "languages": "kk"}

    search = _get(integration_client, SEARCH, q="quiz", **params)
    count = _get(integration_client, COUNT, q="quiz", **params)

    assert search.json()["pagination"]["total_items"] == count.json()["count"] == 2


def test_an_unknown_city_and_sort_key_are_refused_and_no_match_is_an_empty_page(
    integration_client: TestClient, category: UUID, fakes: Fakes
) -> None:
    assert_error_response(
        _search(integration_client, "quiz", category, city_id=str(uuid4())),
        status=422,
        error_code="CITY_INVALID",
    )
    assert_error_response(
        _search(integration_client, "quiz", category, sort_key="created_at"),
        status=422,
        error_code="INVALID_SORT_KEY",
    )

    empty = _search(integration_client, "nothing matches this", category)

    assert empty.status_code == 200
    assert empty.json()["items"] == []
    assert empty.json()["pagination"]["total_items"] == 0
