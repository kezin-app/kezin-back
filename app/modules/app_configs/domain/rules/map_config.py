"""The map configuration staff may save (BRQ-14 S3.4, R7, AC7, AC8).

The tile URL template is an absolute `https://` URL with the `{z}`, `{x}` and `{y}` placeholders
and no placeholder that would send a user identifier to the tile provider (`{user…}`, `{uid…}`,
`{device…}`, `{session…}`, `{phone…}`, `{email…}`, any case). Other placeholders such as `{s}` or
`{r}` stay allowed. User info before the host (`user@`, `user:password@`) is refused too. The
attribution keeps the OpenStreetMap credit; the check reads it with Unicode spaces as plain
spaces, runs of spaces collapsed and `&copy;` or `(c)` as `©`, while the stored text stays what
staff sent.
"""

import re
from urllib.parse import urlsplit

from app.modules.app_configs.domain.exceptions import AttributionRequiredError, TileUrlInvalidError

REQUIRED_PLACEHOLDERS = ("{z}", "{x}", "{y}")
USER_PLACEHOLDER_PREFIXES = ("{user", "{uid", "{device", "{session", "{phone", "{email")
OSM_CREDIT = "© OpenStreetMap contributors"
_COPYRIGHT_SPELLINGS = re.compile(r"&copy;|\(c\)", re.IGNORECASE)
_SPACE_RUNS = re.compile(r" {2,}")


def _is_https_url(value: str) -> bool:
    if any(character.isspace() for character in value):
        return False
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.netloc) and "@" not in parts.netloc


def check_tile_url_template(template: str) -> None:
    """Raises `TileUrlInvalidError` when the template breaks the rule."""
    if not _is_https_url(template):
        raise TileUrlInvalidError()
    if not all(placeholder in template for placeholder in REQUIRED_PLACEHOLDERS):
        raise TileUrlInvalidError()
    lowered = template.lower()
    if any(prefix in lowered for prefix in USER_PLACEHOLDER_PREFIXES):
        raise TileUrlInvalidError()


def _normalized_attribution(text: str) -> str:
    spaced = "".join(" " if character.isspace() else character for character in text)
    return _COPYRIGHT_SPELLINGS.sub("©", _SPACE_RUNS.sub(" ", spaced))


def check_attribution_text(text: str) -> None:
    """Raises `AttributionRequiredError` when the OpenStreetMap credit is missing."""
    if OSM_CREDIT not in _normalized_attribution(text):
        raise AttributionRequiredError()
