from app.common.contracts.media import MediaImageValue
from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.rules.state_transitions import is_displayable
from app.modules.media.domain.rules.storage_keys import cdn_url
from app.modules.media.domain.rules.upload_limits import is_public_purpose


def has_stored_file(record: MediaRecord) -> bool:
    return (
        record.object_key is not None
        and record.file_deleted_at is None
        and record.width is not None
        and record.height is not None
    )


def public_image_value(record: MediaRecord, cdn_base_url: str) -> MediaImageValue | None:
    """The display value of a ready, visible image of a public purpose; `None` otherwise."""
    if (
        not is_displayable(record.status, record.visibility)
        or not is_public_purpose(record.purpose)
        or not has_stored_file(record)
    ):
        return None
    return image_value(record, url=cdn_url(cdn_base_url, _key(record)))


def image_value(record: MediaRecord, *, url: str) -> MediaImageValue:
    assert record.width is not None and record.height is not None
    return MediaImageValue(
        media_id=record.id,
        url=url,
        alt_text=record.alt_text,
        width=record.width,
        height=record.height,
    )


def _key(record: MediaRecord) -> str:
    assert record.object_key is not None
    return record.object_key
