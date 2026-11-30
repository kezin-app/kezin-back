from app.common.contracts.media import MediaImageValue
from app.modules.media.application.mappers.image_value_mapper import (
    has_stored_file,
    image_value,
    public_image_value,
)
from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.interfaces.integrations import ImageUrlSigner
from app.modules.media.domain.rules.state_transitions import is_displayable
from app.modules.media.domain.rules.upload_limits import is_public_purpose

OWN_IMAGE_TTL_SECONDS = 300


async def resolve_owner_image(
    record: MediaRecord, signer: ImageUrlSigner, cdn_base_url: str
) -> MediaImageValue | None:
    """What the owner sees as `image`: set only while the object is ready and visible. A private
    purpose (report evidence) gets a short-lived signed URL."""
    if not is_displayable(record.status, record.visibility) or not has_stored_file(record):
        return None
    if is_public_purpose(record.purpose):
        return public_image_value(record, cdn_base_url)
    assert record.object_key is not None
    url = await signer.sign_get(record.object_key, ttl_seconds=OWN_IMAGE_TTL_SECONDS)
    return image_value(record, url=url)
