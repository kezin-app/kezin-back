# Each story adds the codes it emits, with the statuses of `_errors.md`. The app operation raises
# no module code; `RATE_LIMITED`, `INVALID_SORT_KEY` and `FORBIDDEN` are common, never
# re-registered.
ERROR_STATUS: dict[str, int] = {
    "APP_CONFIG_VERSION_ORDER_INVALID": 422,
    "APP_CONFIG_TILE_URL_INVALID": 422,
    "APP_CONFIG_ATTRIBUTION_REQUIRED": 422,
}
