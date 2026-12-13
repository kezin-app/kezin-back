"""How the staff user search reads its text (`admin_users_list_users`; BRQ-13 S3 step 1).

`auto` picks the mode by the shape of the text: a full international phone number is a phone,
a UUID is a user id (an event id when no user has it), anything else is a display name. An explicit mode must fit the text, or
the search is `SEARCH_QUERY_INVALID`.
"""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Final
from uuid import UUID

from app.modules.users.domain.exceptions import SearchQueryInvalidError

_E164: Final = re.compile(r"^\+[1-9]\d{6,14}$")


class SearchMode(StrEnum):
    PHONE = "phone"
    DISPLAY_NAME = "display_name"
    USER_ID = "user_id"
    EVENT_ID = "event_id"


@dataclass(frozen=True, slots=True)
class ResolvedSearch:
    mode: SearchMode
    text: str
    identifier: UUID | None = None
    or_event: bool = False


def resolve_search(query: str, requested: str) -> ResolvedSearch:
    """The mode and normalized text of a non-empty query; `requested` is a `SearchMode` value
    or `auto`. Raises `SearchQueryInvalidError` when the text does not fit the mode."""
    text = query.strip()
    if not text:
        raise SearchQueryInvalidError()
    mode = _auto_mode(text) if requested == "auto" else _explicit_mode(requested)
    if mode is SearchMode.PHONE:
        if _E164.fullmatch(text) is None:
            raise SearchQueryInvalidError()
        return ResolvedSearch(mode, text)
    if mode is SearchMode.DISPLAY_NAME:
        return ResolvedSearch(mode, text)
    return ResolvedSearch(mode, text, _uuid(text), or_event=requested == "auto")


def _explicit_mode(requested: str) -> SearchMode:
    try:
        return SearchMode(requested)
    except ValueError:
        raise SearchQueryInvalidError() from None


def _auto_mode(text: str) -> SearchMode:
    if _E164.fullmatch(text) is not None:
        return SearchMode.PHONE
    if _uuid_or_none(text) is not None:
        return SearchMode.USER_ID
    return SearchMode.DISPLAY_NAME


def _uuid_or_none(text: str) -> UUID | None:
    try:
        return UUID(text)
    except ValueError:
        return None


def _uuid(text: str) -> UUID:
    identifier = _uuid_or_none(text)
    if identifier is None:
        raise SearchQueryInvalidError()
    return identifier


# The sort keys of the staff user list, the same as the repository's columns (INVALID_SORT_KEY
# for any other key).
LIST_SORT_KEYS: Final = ("created_at", "display_name", "status")
