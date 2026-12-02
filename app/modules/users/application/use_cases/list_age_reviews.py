from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from app.modules.users.application.dto import AdminAgeReviewPageDto
from app.modules.users.application.mappers.admin_age_review_mapper import admin_age_review
from app.modules.users.domain.enums import AgeReviewStatus
from app.modules.users.domain.interfaces.repositories import (
    AdminAgeReviewRepository,
    AdminUserRepository,
)

LIST_SORT_KEYS = ("created_at",)


class ListAgeReviewsUseCase:
    """`admin_users_list_age_reviews` (users.admin.yaml; BRQ-01 A14, AC10; BRQ-13 A7).

    The moderator queue of retried registrations with another date of birth. Roles: all four
    staff roles (read only). A review whose decider is no longer a known staff row shows no
    decider. Sort key: `created_at`; any other is INVALID_SORT_KEY. Reads only.
    """

    def __init__(self, reviews: AdminAgeReviewRepository, users: AdminUserRepository) -> None:
        self._reviews = reviews
        self._users = users

    async def execute(
        self,
        status: AgeReviewStatus | None,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> AdminAgeReviewPageDto:
        if sort_key not in LIST_SORT_KEYS:
            raise InvalidSortKeyError(sort_key, list(LIST_SORT_KEYS))
        records, total = await self._reviews.list_age_reviews(
            status,
            offset=offset,
            limit=limit,
            sort_key=sort_key,
            sorting_method=sorting_method,
        )
        staff = await self._users.get_staff_refs(
            {record.decided_by for record in records if record.decided_by is not None}
        )
        return AdminAgeReviewPageDto(
            items=tuple(admin_age_review(record, staff) for record in records),
            total_items=total,
        )
