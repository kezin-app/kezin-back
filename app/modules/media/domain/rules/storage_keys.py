"""Object keys and URLs (media-design.md "Storage layout").

`staging/{media_id}` is the private upload target. A public file is
`public/{purpose}/{token}.{ext}` with an unguessable token that is never derived from ids.
Report evidence and hidden images live under `restricted/{media_id}`.
"""

import secrets
from typing import Final
from uuid import UUID

from app.modules.media.domain.enums import ImagePurpose
from app.modules.media.domain.rules.upload_limits import is_public_purpose

TOKEN_BYTES: Final = 32
STORED_EXTENSIONS: Final = {"image/jpeg": "jpg", "image/png": "png"}


def new_public_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def staging_key(staging_prefix: str, media_id: UUID) -> str:
    return f"{staging_prefix}/{media_id}"


def public_key(
    public_prefix: str, purpose: ImagePurpose, token: str, stored_content_type: str
) -> str:
    return f"{public_prefix}/{purpose.value}/{token}.{STORED_EXTENSIONS[stored_content_type]}"


def restricted_key(restricted_prefix: str, media_id: UUID) -> str:
    return f"{restricted_prefix}/{media_id}"


def processed_key(
    *,
    purpose: ImagePurpose,
    media_id: UUID,
    stored_content_type: str,
    public_prefix: str,
    restricted_prefix: str,
    token: str,
) -> str:
    """Where the processed file of a ready image is written."""
    if is_public_purpose(purpose):
        return public_key(public_prefix, purpose, token, stored_content_type)
    return restricted_key(restricted_prefix, media_id)


def cdn_url(cdn_base_url: str, object_key: str) -> str:
    return f"{cdn_base_url.rstrip('/')}/{object_key}"
