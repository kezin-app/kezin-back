from uuid import uuid4

import pytest

from app.modules.users.domain.exceptions import SearchQueryInvalidError
from app.modules.users.domain.rules.admin_user_search import SearchMode, resolve_search


@pytest.mark.parametrize(
    ("text", "mode"),
    [
        ("+77011234567", SearchMode.PHONE),
        pytest.param(str(uuid4()), SearchMode.USER_ID, id="user-id"),
        ("Anna", SearchMode.DISPLAY_NAME),
        ("87011234567", SearchMode.DISPLAY_NAME),
        ("+7 701 123", SearchMode.DISPLAY_NAME),
    ],
)
def test_auto_picks_the_mode_by_the_shape_of_the_text(text: str, mode: SearchMode) -> None:
    assert resolve_search(text, "auto").mode is mode


def test_a_uuid_resolves_to_its_identifier_in_both_id_modes() -> None:
    identifier = uuid4()

    assert resolve_search(f" {identifier} ", "user_id").identifier == identifier
    assert resolve_search(str(identifier), "event_id").identifier == identifier


@pytest.mark.parametrize(
    ("text", "requested"),
    [
        ("   ", "auto"),
        ("87011234567", "phone"),
        ("+0123456", "phone"),
        ("Anna", "user_id"),
        ("Anna", "event_id"),
        ("Anna", "unknown_mode"),
    ],
)
def test_a_text_that_does_not_fit_its_mode_is_invalid(text: str, requested: str) -> None:
    with pytest.raises(SearchQueryInvalidError):
        resolve_search(text, requested)


def test_an_explicit_display_name_mode_takes_any_text() -> None:
    assert resolve_search("+77011234567", "display_name").mode is SearchMode.DISPLAY_NAME
