# Owner codes of catalogs. CITY_INVALID and CATALOG_ITEM_INVALID are raised by geo, places,
# events and users; no catalogs operation raises them (catalogs-design.md "Errors").
ERROR_STATUS: dict[str, int] = {
    "CATALOG_ITEM_INVALID": 422,
    "CITY_INVALID": 422,
    "CITY_NOT_FOUND": 404,
}
