# Each story adds the codes it emits, with the statuses of `_errors.md`. INVALID_TOKEN,
# TOKEN_EXPIRED, IDEMPOTENCY_KEY_*, INVALID_SORT_KEY (common) and ACCOUNT_SUSPENDED (auth) are
# raised, never re-registered.
ERROR_STATUS: dict[str, int] = {
    "CHAT_NOT_FOUND": 404,
    "CHAT_MEMBERS_ONLY": 403,
    "CHAT_READ_ONLY": 409,
    "CHAT_RATE_LIMITED": 429,
    "CHAT_MESSAGE_INVALID_LENGTH": 422,
    "CHAT_MESSAGE_NOT_FOUND": 404,
}
