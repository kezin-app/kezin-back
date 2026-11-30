from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.storage import ObjectStorage, get_object_storage
from app.modules.media.application.use_cases.create_upload import CreateUploadUseCase
from app.modules.media.application.use_cases.get_media import GetMediaUseCase
from app.modules.media.infrastructure.integrations.s3_image_url_signer import S3ImageUrlSigner
from app.modules.media.infrastructure.integrations.s3_upload_url_signer import S3UploadUrlSigner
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


def create_upload_use_case(
    session: AsyncSession = Depends(get_db),
    storage: ObjectStorage = Depends(get_object_storage),
) -> CreateUploadUseCase:
    return CreateUploadUseCase(
        SqlAlchemyMediaObjectRepository(session),
        S3UploadUrlSigner(storage),
        SqlAlchemyUnitOfWork(session),
        get_settings().media_staging_prefix,
    )


CreateUploadUseCaseDep = Annotated[CreateUploadUseCase, Depends(create_upload_use_case)]
