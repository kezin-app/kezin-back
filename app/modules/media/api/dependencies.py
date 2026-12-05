from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.events.outbox import EventOutbox
from app.core.config import get_settings
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import get_admin_audit_context, get_event_outbox
from app.core.storage import ObjectStorage, get_object_storage
from app.modules.media.application.use_cases.admin_complete_upload import (
    AdminCompleteUploadUseCase,
)
from app.modules.media.application.use_cases.admin_create_upload import AdminCreateUploadUseCase
from app.modules.media.application.use_cases.complete_upload import CompleteUploadUseCase
from app.modules.media.application.use_cases.create_upload import CreateUploadUseCase
from app.modules.media.application.use_cases.delete_media import DeleteMediaUseCase
from app.modules.media.application.use_cases.get_media import GetMediaUseCase
from app.modules.media.application.use_cases.update_alt_description import (
    UpdateAltDescriptionUseCase,
)
from app.modules.media.infrastructure.integrations.pillow_image_processor import (
    PillowImageProcessor,
)
from app.modules.media.infrastructure.integrations.s3_image_url_signer import S3ImageUrlSigner
from app.modules.media.infrastructure.integrations.s3_media_file_storage import S3MediaFileStorage
from app.modules.media.infrastructure.integrations.s3_upload_url_signer import S3UploadUrlSigner
from app.modules.media.infrastructure.persistence.sqlalchemy_media_attachment_repository import (
    SqlAlchemyMediaAttachmentRepository,
)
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


def get_image_processor() -> PillowImageProcessor:
    return PillowImageProcessor()


def complete_upload_use_case(
    session: AsyncSession = Depends(get_db),
    storage: ObjectStorage = Depends(get_object_storage),
    outbox: EventOutbox = Depends(get_event_outbox),
    processor: PillowImageProcessor = Depends(get_image_processor),
) -> CompleteUploadUseCase:
    settings = get_settings()
    return CompleteUploadUseCase(
        SqlAlchemyMediaObjectRepository(session),
        S3MediaFileStorage(storage),
        processor,
        S3ImageUrlSigner(storage),
        outbox,
        SqlAlchemyUnitOfWork(session),
        public_prefix=settings.media_public_prefix,
        restricted_prefix=settings.media_restricted_prefix,
        cdn_base_url=settings.media_cdn_base_url,
    )


CompleteUploadUseCaseDep = Annotated[CompleteUploadUseCase, Depends(complete_upload_use_case)]


def update_alt_text_use_case(
    session: AsyncSession = Depends(get_db),
    storage: ObjectStorage = Depends(get_object_storage),
) -> UpdateAltDescriptionUseCase:
    return UpdateAltDescriptionUseCase(
        SqlAlchemyMediaObjectRepository(session),
        S3ImageUrlSigner(storage),
        SqlAlchemyUnitOfWork(session),
        get_settings().media_cdn_base_url,
    )


UpdateAltDescriptionUseCaseDep = Annotated[
    UpdateAltDescriptionUseCase, Depends(update_alt_text_use_case)
]


def delete_media_use_case(
    session: AsyncSession = Depends(get_db),
    storage: ObjectStorage = Depends(get_object_storage),
) -> DeleteMediaUseCase:
    return DeleteMediaUseCase(
        SqlAlchemyMediaObjectRepository(session),
        SqlAlchemyMediaAttachmentRepository(session),
        S3MediaFileStorage(storage),
        SqlAlchemyUnitOfWork(session),
    )


DeleteMediaUseCaseDep = Annotated[DeleteMediaUseCase, Depends(delete_media_use_case)]


def admin_create_upload_use_case(
    session: AsyncSession = Depends(get_db),
    storage: ObjectStorage = Depends(get_object_storage),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> AdminCreateUploadUseCase:
    return AdminCreateUploadUseCase(
        SqlAlchemyMediaObjectRepository(session),
        S3UploadUrlSigner(storage),
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
        get_settings().media_staging_prefix,
    )


AdminCreateUploadUseCaseDep = Annotated[
    AdminCreateUploadUseCase, Depends(admin_create_upload_use_case)
]


def admin_complete_upload_use_case(
    session: AsyncSession = Depends(get_db),
    complete: CompleteUploadUseCase = Depends(complete_upload_use_case),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> AdminCompleteUploadUseCase:
    return AdminCompleteUploadUseCase(complete, audit, session)


AdminCompleteUploadUseCaseDep = Annotated[
    AdminCompleteUploadUseCase, Depends(admin_complete_upload_use_case)
]
