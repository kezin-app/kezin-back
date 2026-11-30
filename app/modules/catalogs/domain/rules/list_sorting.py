"""Sort keys of the catalogs list operations (catalogs.yaml). The first key is the default."""

CITY_SORT_KEYS: tuple[str, ...] = ("position", "name")
LANGUAGE_SORT_KEYS: tuple[str, ...] = ("position",)
DISTRICT_SORT_KEYS: tuple[str, ...] = ("name", "position")
CATEGORY_SORT_KEYS: tuple[str, ...] = ("position", "popularity", "name")
POPULARITY_SORT_KEY = "popularity"
