# Each story adds the codes it emits, with the statuses of `_errors.md`. INVALID_SORT_KEY and
# DEPENDENCY_UNAVAILABLE are common: raised here, never re-registered.
ERROR_STATUS: dict[str, int] = {
    "NOTIFICATION_NOT_FOUND": 404,  # 20-3
    "NOTIFICATION_TYPE_LOCKED": 422,  # 20-4
    "PUSH_TOKEN_INVALID": 422,  # 20-4 (reused by 20-14)
    "ADMIN_STAFF_ALERT_NOT_FOUND": 404,  # 20-13
}
