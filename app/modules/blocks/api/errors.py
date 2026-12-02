# Each story adds the codes it emits, with the statuses of `_errors.md`. INVALID_SORT_KEY,
# FORBIDDEN and DEPENDENCY_UNAVAILABLE are common: raised here, never re-registered.
ERROR_STATUS: dict[str, int] = {
    "BLOCK_TARGET_NOT_FOUND": 404,
    "CANNOT_BLOCK_SELF": 422,
    "BLOCK_TARGET_NOT_ALLOWED": 403,
    "BLOCK_NOT_FOUND": 404,
}
