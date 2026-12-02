from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.app_config import AppConfigReader
from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.eligibility import OrganizerEligibilityReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.media import MediaAttachmentService, MediaReader
from app.common.contracts.moderation_restrictions import ModerationRestrictionReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.contracts.people import PersonReader
from app.common.contracts.place_catalog import PlaceCatalogReader
from app.common.contracts.text_screening import TextScreeningService
from app.common.events.outbox import EventOutbox
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_app_config_reader,
    get_attendance_stats_reader,
    get_catalog_reader,
    get_event_membership_reader,
    get_event_outbox,
    get_media_attachment_service,
    get_media_reader,
    get_moderation_restriction_reader,
    get_organizer_eligibility_reader,
    get_organizer_event_stats_reader,
    get_participation_terms_service,
    get_person_reader,
    get_place_catalog_reader,
    get_text_screening_service,
)
from app.modules.events.application.dto import EventViewReaders
from app.modules.events.application.use_cases.cancel_event import CancelEventUseCase
from app.modules.events.application.use_cases.create_event import CreateEventUseCase
from app.modules.events.application.use_cases.delete_event import DeleteEventUseCase
from app.modules.events.application.use_cases.publish_event import PublishEventUseCase
from app.modules.events.application.use_cases.update_event import UpdateEventUseCase
from app.modules.events.infrastructure.persistence.sqlalchemy_event_lifecycle_repository import (
    SqlAlchemyEventLifecycleRepository,
)


def event_view_readers(
    catalogs: CatalogReader = Depends(get_catalog_reader),
    places: PlaceCatalogReader = Depends(get_place_catalog_reader),
    media: MediaReader = Depends(get_media_reader),
    people: PersonReader = Depends(get_person_reader),
    organizer_stats: OrganizerEventStatsReader = Depends(get_organizer_event_stats_reader),
    attendance_stats: AttendanceStatsReader = Depends(get_attendance_stats_reader),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
) -> EventViewReaders:
    return EventViewReaders(
        catalogs=catalogs,
        places=places,
        media=media,
        people=people,
        organizer_stats=organizer_stats,
        attendance_stats=attendance_stats,
        membership=membership,
    )


EventViewReadersDep = Annotated[EventViewReaders, Depends(event_view_readers)]


def create_event_use_case(
    session: AsyncSession = Depends(get_db),
    readers: EventViewReaders = Depends(event_view_readers),
    eligibility: OrganizerEligibilityReader = Depends(get_organizer_eligibility_reader),
    restrictions: ModerationRestrictionReader = Depends(get_moderation_restriction_reader),
    screening: TextScreeningService = Depends(get_text_screening_service),
    app_config: AppConfigReader = Depends(get_app_config_reader),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    terms: ParticipationTermsService = Depends(get_participation_terms_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> CreateEventUseCase:
    return CreateEventUseCase(
        SqlAlchemyEventLifecycleRepository(session),
        readers,
        eligibility,
        restrictions,
        screening,
        app_config,
        media,
        terms,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


CreateEventUseCaseDep = Annotated[CreateEventUseCase, Depends(create_event_use_case)]


def publish_event_use_case(
    session: AsyncSession = Depends(get_db),
    readers: EventViewReaders = Depends(event_view_readers),
    eligibility: OrganizerEligibilityReader = Depends(get_organizer_eligibility_reader),
    restrictions: ModerationRestrictionReader = Depends(get_moderation_restriction_reader),
    screening: TextScreeningService = Depends(get_text_screening_service),
    app_config: AppConfigReader = Depends(get_app_config_reader),
    terms: ParticipationTermsService = Depends(get_participation_terms_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> PublishEventUseCase:
    return PublishEventUseCase(
        SqlAlchemyEventLifecycleRepository(session),
        readers,
        eligibility,
        restrictions,
        screening,
        app_config,
        terms,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def delete_event_use_case(
    session: AsyncSession = Depends(get_db),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> DeleteEventUseCase:
    return DeleteEventUseCase(
        SqlAlchemyEventLifecycleRepository(session),
        media,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


PublishEventUseCaseDep = Annotated[PublishEventUseCase, Depends(publish_event_use_case)]
DeleteEventUseCaseDep = Annotated[DeleteEventUseCase, Depends(delete_event_use_case)]


def update_event_use_case(
    session: AsyncSession = Depends(get_db),
    readers: EventViewReaders = Depends(event_view_readers),
    screening: TextScreeningService = Depends(get_text_screening_service),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    terms: ParticipationTermsService = Depends(get_participation_terms_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> UpdateEventUseCase:
    return UpdateEventUseCase(
        SqlAlchemyEventLifecycleRepository(session),
        readers,
        screening,
        media,
        terms,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


UpdateEventUseCaseDep = Annotated[UpdateEventUseCase, Depends(update_event_use_case)]


def cancel_event_use_case(
    session: AsyncSession = Depends(get_db),
    readers: EventViewReaders = Depends(event_view_readers),
    terms: ParticipationTermsService = Depends(get_participation_terms_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> CancelEventUseCase:
    return CancelEventUseCase(
        SqlAlchemyEventLifecycleRepository(session),
        readers,
        terms,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


CancelEventUseCaseDep = Annotated[CancelEventUseCase, Depends(cancel_event_use_case)]
