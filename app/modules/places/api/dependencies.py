from typing import Annotated

from fastapi import Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.contracts.access_tokens import AccessTokenService
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_activity import EventActivityReader
from app.common.contracts.media import MediaAttachmentService, MediaReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.common.pagination.schemas import SortingMethod
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_access_token_service,
    get_admin_audit_context,
    get_catalog_reader,
    get_event_activity_reader,
    get_event_outbox,
    get_media_attachment_service,
    get_media_reader,
    get_person_reader,
)
from app.modules.places.application.use_cases.archive_place import ArchivePlaceUseCase
from app.modules.places.application.use_cases.create_place import CreatePlaceUseCase
from app.modules.places.application.use_cases.get_admin_place import GetAdminPlaceUseCase
from app.modules.places.application.use_cases.get_place import GetPlaceUseCase
from app.modules.places.application.use_cases.list_admin_places import ListAdminPlacesUseCase
from app.modules.places.application.use_cases.list_places import ListPlacesUseCase
from app.modules.places.application.use_cases.restore_place import RestorePlaceUseCase
from app.modules.places.application.use_cases.update_place import UpdatePlaceUseCase
from app.modules.places.infrastructure.persistence.sqlalchemy_admin_place_repository import (
    SqlAlchemyAdminPlaceRepository,
)
from app.modules.places.infrastructure.persistence.sqlalchemy_place_list_repository import (
    SqlAlchemyPlaceListRepository,
)
from app.modules.places.infrastructure.persistence.sqlalchemy_place_repository import (
    SqlAlchemyPlaceRepository,
)

SORTING_METHOD_PARAMETER = "sorting_method"


def explicit_sorting_method(
    request: Request,
    sorting_method: Annotated[
        SortingMethod,
        Query(
            description=(
                "Direction. When omitted each sort key uses its natural direction: popularity "
                "descending, distance and name ascending."
            ),
        ),
    ] = SortingMethod.DESC,
) -> SortingMethod | None:
    """The direction the client sent, or None: the contract default (`desc`) would put the
    farthest place first for `distance`, so the use case picks the natural direction instead."""
    return sorting_method if SORTING_METHOD_PARAMETER in request.query_params else None


ExplicitSortingMethodDep = Annotated[SortingMethod | None, Depends(explicit_sorting_method)]


def list_places_use_case(
    session: AsyncSession = Depends(get_db),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    activity: EventActivityReader = Depends(get_event_activity_reader),
    media: MediaReader = Depends(get_media_reader),
) -> ListPlacesUseCase:
    return ListPlacesUseCase(
        SqlAlchemyPlaceRepository(session),
        SqlAlchemyPlaceListRepository(session),
        catalogs,
        activity,
        media,
    )


ListPlacesUseCaseDep = Annotated[ListPlacesUseCase, Depends(list_places_use_case)]


def get_place_use_case(
    session: AsyncSession = Depends(get_db),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    activity: EventActivityReader = Depends(get_event_activity_reader),
    media: MediaReader = Depends(get_media_reader),
) -> GetPlaceUseCase:
    return GetPlaceUseCase(SqlAlchemyPlaceRepository(session), catalogs, activity, media)


GetPlaceUseCaseDep = Annotated[GetPlaceUseCase, Depends(get_place_use_case)]


async def is_signed_in(
    request: Request,
    service: Annotated[AccessTokenService, Depends(get_access_token_service)],
) -> bool:
    """True for a request with a valid user (app) token, False for a guest or a staff token. A token that is present
    but invalid is 401, like on every other operation that accepts one. The header is read here
    and not through the bearer scheme, so the OpenAPI security stays the contract's
    `[{}, UserBearer]` declared by the route."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return False
    claims = await service.validate(token.strip())
    return claims.kind == "app"


IsSignedInDep = Annotated[bool, Depends(is_signed_in)]


def list_admin_places_use_case(
    session: AsyncSession = Depends(get_db),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    media: MediaReader = Depends(get_media_reader),
) -> ListAdminPlacesUseCase:
    return ListAdminPlacesUseCase(
        SqlAlchemyPlaceRepository(session), SqlAlchemyAdminPlaceRepository(session), catalogs, media
    )


ListAdminPlacesUseCaseDep = Annotated[ListAdminPlacesUseCase, Depends(list_admin_places_use_case)]


def get_admin_place_use_case(
    session: AsyncSession = Depends(get_db),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    activity: EventActivityReader = Depends(get_event_activity_reader),
    media: MediaReader = Depends(get_media_reader),
    people: PersonReader = Depends(get_person_reader),
) -> GetAdminPlaceUseCase:
    return GetAdminPlaceUseCase(
        SqlAlchemyPlaceRepository(session),
        SqlAlchemyAdminPlaceRepository(session),
        catalogs,
        activity,
        media,
        people,
    )


GetAdminPlaceUseCaseDep = Annotated[GetAdminPlaceUseCase, Depends(get_admin_place_use_case)]


def create_place_use_case(
    session: AsyncSession = Depends(get_db),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    activity: EventActivityReader = Depends(get_event_activity_reader),
    media: MediaReader = Depends(get_media_reader),
    attachments: MediaAttachmentService = Depends(get_media_attachment_service),
    people: PersonReader = Depends(get_person_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> CreatePlaceUseCase:
    return CreatePlaceUseCase(
        SqlAlchemyPlaceRepository(session),
        SqlAlchemyAdminPlaceRepository(session),
        catalogs,
        activity,
        media,
        attachments,
        people,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


CreatePlaceUseCaseDep = Annotated[CreatePlaceUseCase, Depends(create_place_use_case)]


def update_place_use_case(
    session: AsyncSession = Depends(get_db),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    activity: EventActivityReader = Depends(get_event_activity_reader),
    media: MediaReader = Depends(get_media_reader),
    attachments: MediaAttachmentService = Depends(get_media_attachment_service),
    people: PersonReader = Depends(get_person_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> UpdatePlaceUseCase:
    return UpdatePlaceUseCase(
        SqlAlchemyPlaceRepository(session),
        SqlAlchemyAdminPlaceRepository(session),
        catalogs,
        activity,
        media,
        attachments,
        people,
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


UpdatePlaceUseCaseDep = Annotated[UpdatePlaceUseCase, Depends(update_place_use_case)]


def archive_place_use_case(
    session: AsyncSession = Depends(get_db),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    activity: EventActivityReader = Depends(get_event_activity_reader),
    media: MediaReader = Depends(get_media_reader),
    people: PersonReader = Depends(get_person_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ArchivePlaceUseCase:
    return ArchivePlaceUseCase(
        SqlAlchemyPlaceRepository(session),
        SqlAlchemyAdminPlaceRepository(session),
        catalogs,
        activity,
        media,
        people,
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


ArchivePlaceUseCaseDep = Annotated[ArchivePlaceUseCase, Depends(archive_place_use_case)]


def restore_place_use_case(
    session: AsyncSession = Depends(get_db),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    activity: EventActivityReader = Depends(get_event_activity_reader),
    media: MediaReader = Depends(get_media_reader),
    people: PersonReader = Depends(get_person_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> RestorePlaceUseCase:
    return RestorePlaceUseCase(
        SqlAlchemyPlaceRepository(session),
        SqlAlchemyAdminPlaceRepository(session),
        catalogs,
        activity,
        media,
        people,
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


RestorePlaceUseCaseDep = Annotated[RestorePlaceUseCase, Depends(restore_place_use_case)]
