# Each story adds the codes it emits, with the statuses of `_errors.md`. CITY_INVALID is owned by
# catalogs and INVALID_SORT_KEY and RATE_LIMITED are common: raised here, never re-registered.
ERROR_STATUS: dict[str, int] = {
    "PLACE_NOT_FOUND": 404,
    "PLACE_KIND_FIELDS_INVALID": 422,
    "PLACE_HOURS_INVALID": 422,
    "PLACE_PHOTO_INVALID": 422,
    "PLACE_PHOTO_ALT_TEXT_REQUIRED": 422,
    "PLACE_ARCHIVED": 409,
    "PLACE_CHANGED": 409,
    "PLACE_NOT_ARCHIVED": 409,
}
