# Codes `analytics.md` §8 assigns to `analytics`. RATE_LIMITED, INVALID_SORT_KEY and FORBIDDEN
# (common) are raised, not registered.
ERROR_STATUS: dict[str, int] = {
    "ANALYTICS_BATCH_INVALID": 422,
    "ANALYTICS_RANGE_INVALID": 422,
}
