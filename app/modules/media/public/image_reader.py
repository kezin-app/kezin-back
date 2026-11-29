"""`MediaReader` over the media tables (`_ports.md`; BRQ-02 A16; BRQ-11 AC11; BRQ-13 S1 step 3).

`get_images` answers only ready, visible images of a public purpose whose file still exists, so a
hidden, removed, rejected or unfinished image is simply absent and every viewer sees the default.
`get_restricted_images` is for staff and case review: ready images of any visibility, report
evidence included, as short-lived signed URLs. A database failure fails closed with
`DEPENDENCY_UNAVAILABLE`.
"""

from collections.abc import Collection, Mapping, Sequence
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from app.common.contracts.media import MediaImageValue
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.media.application.mappers.image_value_mapper import (
    has_stored_file,
    image_value,
    public_image_value,
)
from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.enums import MediaStatus
from app.modules.media.domain.interfaces.integrations import ImageUrlSigner
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository

_DEPENDENCY = "database"


class MediaImageReader:
    def __init__(
        self, repository: MediaObjectRepository, signer: ImageUrlSigner, cdn_base_url: str
    ) -> None:
        self._repository = repository
        self._signer = signer
        self._cdn_base_url = cdn_base_url

    async def get_images(self, media_ids: Collection[UUID]) -> Mapping[UUID, MediaImageValue]:
        records = await self._list(media_ids)
        images = {record.id: public_image_value(record, self._cdn_base_url) for record in records}
        return {media_id: image for media_id, image in images.items() if image is not None}

    async def get_restricted_images(
        self, media_ids: Collection[UUID], ttl_seconds: int = 300
    ) -> Mapping[UUID, MediaImageValue]:
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be at least 1")
        images: dict[UUID, MediaImageValue] = {}
        for record in await self._list(media_ids):
            if record.status is not MediaStatus.READY or not has_stored_file(record):
                continue
            assert record.object_key is not None
            url = await self._signer.sign_get(record.object_key, ttl_seconds=ttl_seconds)
            images[record.id] = image_value(record, url=url)
        return images

    async def _list(self, media_ids: Collection[UUID]) -> Sequence[MediaRecord]:
        if not media_ids:
            return []
        try:
            return await self._repository.list_by_ids(media_ids)
        except SQLAlchemyError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
