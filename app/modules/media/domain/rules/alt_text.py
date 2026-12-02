"""Alt text of an image (BRQ-02 S9.4, R12; BRQ-04 R7)."""

from app.modules.media.domain.rules.upload_limits import ALT_TEXT_MAX_LENGTH


def normalize_alt_text(value: str | None) -> str | None:
    """Trimmed text; an empty or whitespace-only value is `None` (clears the description)."""
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed or None


def is_valid_alt_text(value: str | None) -> bool:
    normalized = normalize_alt_text(value)
    return normalized is None or len(normalized) <= ALT_TEXT_MAX_LENGTH
