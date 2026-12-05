from dataclasses import replace

from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.common.pagination.schemas import SortingMethod
from app.modules.reports.application.dto import AdminStopWordPageDto
from app.modules.reports.application.operations.build_stop_word_views_operation import (
    build_stop_word_views,
)
from app.modules.reports.domain.entities import StopWordFilter
from app.modules.reports.domain.interfaces.repositories import StopWordRepository
from app.modules.reports.domain.rules.stop_words import normalize_text


class ListAdminStopWordsUseCase:
    """`admin_reports_list_stop_words` (reports.admin.yaml; BRQ-04 S5 step 1, R11, 4.7
    stopword; BRQ-13 4.3).

    Roles: super_admin, admin, moderator, support. Active terms by default, or the archived
    ones; `q` matches inside the normalized term. Sort keys `term` (default), `added_at`,
    `updated_at`. Reads only.
    """

    def __init__(
        self, words: StopWordRepository, people: PersonReader, accounts: AccountReader
    ) -> None:
        self._words = words
        self._people = people
        self._accounts = accounts

    async def execute(
        self,
        word_filter: StopWordFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> AdminStopWordPageDto:
        if word_filter.query is not None:
            query = normalize_text(word_filter.query)
            if not query:
                # Blanks match no term; never drop the filter and list everything.
                return AdminStopWordPageDto(items=(), total_items=0)
            word_filter = replace(word_filter, query=query)
        records, total = await self._words.list_page(
            word_filter,
            offset=offset,
            limit=limit,
            sort_key=sort_key,
            sorting_method=sorting_method,
        )
        items = await build_stop_word_views(self._people, self._accounts, records)
        return AdminStopWordPageDto(items=items, total_items=total)
