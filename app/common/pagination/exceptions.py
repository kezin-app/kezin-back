import logging

from app.common.exceptions.base import ApplicationError


class InvalidSortKeyError(ApplicationError):
    log_level = logging.INFO

    def __init__(self, sort_key: str, allowed_sort_keys: list[str]) -> None:
        self.sort_key = sort_key
        self.allowed_sort_keys = allowed_sort_keys
        super().__init__(
            "INVALID_SORT_KEY",
            log_context={"sort_key": sort_key, "allowed_sort_keys": allowed_sort_keys},
        )
