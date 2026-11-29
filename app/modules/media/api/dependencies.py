from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.storage import ObjectStorage, get_object_storage
from app.modules.media.application.use_cases.get_media import GetMediaUseCase
from app.modules.media.infrastructure.integrations.s3_image_url_signer import S3ImageUrlSigner
from app.modules.media.infrastructure.persistence.sqlalchemy_media_object_repository import (
    SqlAlchemyMediaObjectRepository,
)


def get_media_use_case(
    session: AsyncSession = Depends(get_db),
    storage: ObjectStorage = Depends(get_object_storage),
) -> GetMediaUseCase:
    return GetMediaUseCase(
        SqlAlchemyMediaObjectRepository(session),
        S3ImageUrlSigner(storage),
        get_settings().media_cdn_base_url,
    )


GetMediaUseCaseDep = Annotated[GetMediaUseCase, Depends(get_media_use_case)]
