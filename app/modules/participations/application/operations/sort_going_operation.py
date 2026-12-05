from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.contracts.people import PersonRefValue
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import pagination_offset
from app.modules.participations.domain.interfaces.repositories import GoingParticipant

SORT_KEYS = ("joined_at", "display_name")

GoingRow = tuple[GoingParticipant, PersonRefValue]


def check_sort_key(request: BaseListRequest) -> None:
    if request.sort_key not in SORT_KEYS:
        raise InvalidSortKeyError(request.sort_key, list(SORT_KEYS))


def sort_going(
    going: Sequence[GoingParticipant],
    people: Mapping[UUID, PersonRefValue],
    request: BaseListRequest,
) -> list[GoingRow]:
    """Going participants with their person, ordered by `joined_at` or `display_name`.

    The going list of one event is bounded by its capacity, so it is sorted and paged in memory
    with the person refs users owns (no join to another module's table). A person missing from
    `PersonReader` is dropped.
    """
    rows = [(row, people[row.user_id]) for row in going if row.user_id in people]
    if request.sort_key == "display_name":
        rows.sort(key=lambda pair: (pair[1].display_name.casefold(), pair[0].participation_id))
    else:
        rows.sort(key=lambda pair: (pair[0].joined_at, pair[0].participation_id))
    if request.sorting_method == SortingMethod.DESC:
        rows.reverse()
    return rows


def page_of[T](items: Sequence[T], request: BaseListRequest) -> list[T]:
    start = pagination_offset(request)
    return list(items[start : start + request.limit])
