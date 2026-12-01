from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.admin.setup_link import SetupLinkBuilder
from app.common.authorization.repositories import AccessStateStore
from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.automated_decisions import AutomatedDecisionReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.identity import IdentityReader, RegistrationIdentityService
from app.common.contracts.legal_documents import LegalDocumentVersionReader
from app.common.contracts.media import MediaAttachmentService, MediaReader
from app.common.contracts.open_matters import OpenMattersReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.phone_challenge import PhoneChallengeService
from app.common.contracts.reliability import ReliabilityReader
from app.common.contracts.sessions import SessionService
from app.common.contracts.staff_credentials import StaffCredentialReader, StaffCredentialService
from app.common.contracts.text_screening import TextScreeningService
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.events.outbox import EventOutbox
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_access_state_store,
    get_admin_audit_context,
    get_attendance_stats_reader,
    get_automated_decision_reader,
    get_block_reader,
    get_catalog_reader,
    get_event_membership_reader,
    get_event_outbox,
    get_event_reader,
    get_identity_reader,
    get_legal_document_version_reader,
    get_media_attachment_service,
    get_media_reader,
    get_open_matters_reader,
    get_organizer_event_stats_reader,
    get_phone_challenge_service,
    get_registration_identity_service,
    get_reliability_reader,
    get_session_service,
    get_setup_link_builder,
    get_staff_credential_reader,
    get_staff_credential_service,
    get_text_screening_service,
    get_working_day_calendar_reader,
)
from app.core.storage import ObjectStorage, get_object_storage
from app.modules.users.application.dto import ProfileSources
from app.modules.users.application.use_cases.accept_risk_acknowledgment import (
    AcceptRiskAcknowledgmentUseCase,
)
from app.modules.users.application.use_cases.change_staff_role import ChangeStaffRoleUseCase
from app.modules.users.application.use_cases.create_data_subject_request import (
    CreateDataSubjectRequestUseCase,
)
from app.modules.users.application.use_cases.create_legal_hold import CreateLegalHoldUseCase
from app.modules.users.application.use_cases.create_staff_account import CreateStaffAccountUseCase
from app.modules.users.application.use_cases.decide_age_review import DecideAgeReviewUseCase
from app.modules.users.application.use_cases.disable_staff_account import DisableStaffAccountUseCase
from app.modules.users.application.use_cases.enable_staff_account import EnableStaffAccountUseCase
from app.modules.users.application.use_cases.execute_data_subject_request import (
    ExecuteDataSubjectRequestUseCase,
)
from app.modules.users.application.use_cases.get_admin_user import GetAdminUserUseCase
from app.modules.users.application.use_cases.get_consents import GetConsentsUseCase
from app.modules.users.application.use_cases.get_current_user import GetCurrentUserUseCase
from app.modules.users.application.use_cases.get_data_export import GetDataExportUseCase
from app.modules.users.application.use_cases.get_data_export_download import (
    GetDataExportDownloadUseCase,
)
from app.modules.users.application.use_cases.get_own_profile import GetOwnProfileUseCase
from app.modules.users.application.use_cases.get_public_profile import GetPublicProfileUseCase
from app.modules.users.application.use_cases.get_settings import GetSettingsUseCase
from app.modules.users.application.use_cases.list_account_deletions import (
    ListAccountDeletionsUseCase,
)
from app.modules.users.application.use_cases.list_admin_users import ListAdminUsersUseCase
from app.modules.users.application.use_cases.list_age_reviews import ListAgeReviewsUseCase
from app.modules.users.application.use_cases.list_data_subject_requests import (
    ListDataSubjectRequestsUseCase,
)
from app.modules.users.application.use_cases.list_staff_accounts import ListStaffAccountsUseCase
from app.modules.users.application.use_cases.preview_account_deletion import (
    PreviewAccountDeletionUseCase,
)
from app.modules.users.application.use_cases.record_consent import RecordConsentUseCase
from app.modules.users.application.use_cases.register_user import RegisterUserUseCase
from app.modules.users.application.use_cases.reissue_staff_setup_link import (
    ReissueStaffSetupLinkUseCase,
)
from app.modules.users.application.use_cases.release_legal_hold import ReleaseLegalHoldUseCase
from app.modules.users.application.use_cases.remove_own_photo import RemoveOwnPhotoUseCase
from app.modules.users.application.use_cases.request_account_deletion import (
    RequestAccountDeletionUseCase,
)
from app.modules.users.application.use_cases.request_data_export import RequestDataExportUseCase
from app.modules.users.application.use_cases.revoke_staff_sessions import (
    RevokeStaffSessionsUseCase,
)
from app.modules.users.application.use_cases.set_commercial_badge import SetCommercialBadgeUseCase
from app.modules.users.application.use_cases.set_commercial_status import (
    SetCommercialStatusUseCase,
)
from app.modules.users.application.use_cases.set_own_photo import SetOwnPhotoUseCase
from app.modules.users.application.use_cases.update_own_profile import UpdateOwnProfileUseCase
from app.modules.users.application.use_cases.update_settings import UpdateSettingsUseCase
from app.modules.users.application.use_cases.verify_data_subject_request import (
    VerifyDataSubjectRequestUseCase,
)
from app.modules.users.domain.enums import ProfilePhoto
from app.modules.users.infrastructure.persistence.sqlalchemy_account_deletion_repository import (
    SqlAlchemyAccountDeletionRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_account_hold_repository import (
    SqlAlchemyAccountHoldRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_account_repository import (
    SqlAlchemyAccountRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_admin_age_review_repository import (
    SqlAlchemyAdminAgeReviewRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_admin_deletion_repository import (
    SqlAlchemyAdminDeletionRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_admin_user_repository import (
    SqlAlchemyAdminUserRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_consent_repository import (
    SqlAlchemyConsentRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_data_export_repository import (
    SqlAlchemyDataExportRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_data_subject_request_repository import (
    SqlAlchemyDataSubjectRequestRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_identity_flag_repository import (
    SqlAlchemyIdentityFlagRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_legal_hold_repository import (
    SqlAlchemyLegalHoldRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_registration_repository import (
    SqlAlchemyRegistrationRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_staff_account_repository import (
    SqlAlchemyStaffAccountRepository,
)


def get_current_user_use_case(
    session: AsyncSession = Depends(get_db),
    identities: IdentityReader = Depends(get_identity_reader),
    legal_documents: LegalDocumentVersionReader = Depends(get_legal_document_version_reader),
    media: MediaReader = Depends(get_media_reader),
) -> GetCurrentUserUseCase:
    return GetCurrentUserUseCase(
        SqlAlchemyAccountRepository(session),
        SqlAlchemyConsentRepository(session),
        identities,
        legal_documents,
        SqlAlchemyUnitOfWork(session),
        media,
    )


def get_settings_use_case(session: AsyncSession = Depends(get_db)) -> GetSettingsUseCase:
    return GetSettingsUseCase(SqlAlchemyAccountRepository(session), SqlAlchemyUnitOfWork(session))


def update_settings_use_case(session: AsyncSession = Depends(get_db)) -> UpdateSettingsUseCase:
    return UpdateSettingsUseCase(
        SqlAlchemyAccountRepository(session), SqlAlchemyUnitOfWork(session)
    )


def register_user_use_case(
    session: AsyncSession = Depends(get_db),
    identities: RegistrationIdentityService = Depends(get_registration_identity_service),
    sessions: SessionService = Depends(get_session_service),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    legal_documents: LegalDocumentVersionReader = Depends(get_legal_document_version_reader),
    screening: TextScreeningService = Depends(get_text_screening_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> RegisterUserUseCase:
    return RegisterUserUseCase(
        SqlAlchemyRegistrationRepository(session),
        SqlAlchemyConsentRepository(session),
        SqlAlchemyIdentityFlagRepository(session),
        identities,
        sessions,
        catalogs,
        legal_documents,
        screening,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def get_profile_sources(
    catalogs: CatalogReader = Depends(get_catalog_reader),
    media: MediaReader = Depends(get_media_reader),
    organizer_stats: OrganizerEventStatsReader = Depends(get_organizer_event_stats_reader),
    attendance_stats: AttendanceStatsReader = Depends(get_attendance_stats_reader),
) -> ProfileSources:
    return ProfileSources(
        catalogs=catalogs,
        media=media,
        organizer_stats=organizer_stats,
        attendance_stats=attendance_stats,
    )


def get_own_profile_use_case(
    session: AsyncSession = Depends(get_db),
    sources: ProfileSources = Depends(get_profile_sources),
    reliabilities: ReliabilityReader = Depends(get_reliability_reader),
    decisions: AutomatedDecisionReader = Depends(get_automated_decision_reader),
) -> GetOwnProfileUseCase:
    return GetOwnProfileUseCase(
        SqlAlchemyAccountRepository(session), sources, reliabilities, decisions
    )


def update_own_profile_use_case(
    session: AsyncSession = Depends(get_db),
    screening: TextScreeningService = Depends(get_text_screening_service),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    sources: ProfileSources = Depends(get_profile_sources),
    reliabilities: ReliabilityReader = Depends(get_reliability_reader),
    decisions: AutomatedDecisionReader = Depends(get_automated_decision_reader),
) -> UpdateOwnProfileUseCase:
    return UpdateOwnProfileUseCase(
        SqlAlchemyAccountRepository(session),
        screening,
        catalogs,
        sources,
        reliabilities,
        decisions,
        SqlAlchemyUnitOfWork(session),
    )


def _set_photo_use_case(
    photo: ProfilePhoto,
    session: AsyncSession,
    media: MediaAttachmentService,
    sources: ProfileSources,
    reliabilities: ReliabilityReader,
    decisions: AutomatedDecisionReader,
) -> SetOwnPhotoUseCase:
    return SetOwnPhotoUseCase(
        SqlAlchemyAccountRepository(session),
        media,
        session,
        sources,
        reliabilities,
        decisions,
        SqlAlchemyUnitOfWork(session),
        photo,
    )


def _remove_photo_use_case(
    photo: ProfilePhoto,
    session: AsyncSession,
    media: MediaAttachmentService,
    sources: ProfileSources,
    reliabilities: ReliabilityReader,
    decisions: AutomatedDecisionReader,
) -> RemoveOwnPhotoUseCase:
    return RemoveOwnPhotoUseCase(
        SqlAlchemyAccountRepository(session),
        media,
        session,
        sources,
        reliabilities,
        decisions,
        SqlAlchemyUnitOfWork(session),
        photo,
    )


def set_avatar_use_case(
    session: AsyncSession = Depends(get_db),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    sources: ProfileSources = Depends(get_profile_sources),
    reliabilities: ReliabilityReader = Depends(get_reliability_reader),
    decisions: AutomatedDecisionReader = Depends(get_automated_decision_reader),
) -> SetOwnPhotoUseCase:
    return _set_photo_use_case(
        ProfilePhoto.AVATAR, session, media, sources, reliabilities, decisions
    )


def set_cover_use_case(
    session: AsyncSession = Depends(get_db),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    sources: ProfileSources = Depends(get_profile_sources),
    reliabilities: ReliabilityReader = Depends(get_reliability_reader),
    decisions: AutomatedDecisionReader = Depends(get_automated_decision_reader),
) -> SetOwnPhotoUseCase:
    return _set_photo_use_case(
        ProfilePhoto.COVER, session, media, sources, reliabilities, decisions
    )


def remove_avatar_use_case(
    session: AsyncSession = Depends(get_db),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    sources: ProfileSources = Depends(get_profile_sources),
    reliabilities: ReliabilityReader = Depends(get_reliability_reader),
    decisions: AutomatedDecisionReader = Depends(get_automated_decision_reader),
) -> RemoveOwnPhotoUseCase:
    return _remove_photo_use_case(
        ProfilePhoto.AVATAR, session, media, sources, reliabilities, decisions
    )


def remove_cover_use_case(
    session: AsyncSession = Depends(get_db),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    sources: ProfileSources = Depends(get_profile_sources),
    reliabilities: ReliabilityReader = Depends(get_reliability_reader),
    decisions: AutomatedDecisionReader = Depends(get_automated_decision_reader),
) -> RemoveOwnPhotoUseCase:
    return _remove_photo_use_case(
        ProfilePhoto.COVER, session, media, sources, reliabilities, decisions
    )


def set_commercial_status_use_case(
    session: AsyncSession = Depends(get_db),
    sources: ProfileSources = Depends(get_profile_sources),
    reliabilities: ReliabilityReader = Depends(get_reliability_reader),
    decisions: AutomatedDecisionReader = Depends(get_automated_decision_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> SetCommercialStatusUseCase:
    return SetCommercialStatusUseCase(
        SqlAlchemyAccountRepository(session),
        sources,
        reliabilities,
        decisions,
        outbox,
        SqlAlchemyUnitOfWork(session),
    )


def get_public_profile_use_case(
    session: AsyncSession = Depends(get_db),
    blocks: BlockReader = Depends(get_block_reader),
    sources: ProfileSources = Depends(get_profile_sources),
) -> GetPublicProfileUseCase:
    return GetPublicProfileUseCase(SqlAlchemyAccountRepository(session), blocks, sources)


def get_consents_use_case(
    session: AsyncSession = Depends(get_db),
    legal_documents: LegalDocumentVersionReader = Depends(get_legal_document_version_reader),
) -> GetConsentsUseCase:
    return GetConsentsUseCase(
        SqlAlchemyConsentRepository(session), legal_documents, SqlAlchemyUnitOfWork(session)
    )


def record_consent_use_case(
    session: AsyncSession = Depends(get_db),
    legal_documents: LegalDocumentVersionReader = Depends(get_legal_document_version_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> RecordConsentUseCase:
    return RecordConsentUseCase(
        SqlAlchemyConsentRepository(session),
        legal_documents,
        outbox,
        SqlAlchemyUnitOfWork(session),
    )


def accept_risk_acknowledgment_use_case(
    session: AsyncSession = Depends(get_db),
    legal_documents: LegalDocumentVersionReader = Depends(get_legal_document_version_reader),
) -> AcceptRiskAcknowledgmentUseCase:
    return AcceptRiskAcknowledgmentUseCase(
        SqlAlchemyConsentRepository(session), legal_documents, SqlAlchemyUnitOfWork(session)
    )


def preview_account_deletion_use_case(
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
) -> PreviewAccountDeletionUseCase:
    return PreviewAccountDeletionUseCase(events, memberships)


def request_account_deletion_use_case(
    session: AsyncSession = Depends(get_db),
    working_days: WorkingDayCalendarReader = Depends(get_working_day_calendar_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    sessions: SessionService = Depends(get_session_service),
    access_state: AccessStateStore = Depends(get_access_state_store),
) -> RequestAccountDeletionUseCase:
    return RequestAccountDeletionUseCase(
        SqlAlchemyAccountHoldRepository(session),
        SqlAlchemyAccountDeletionRepository(session),
        SqlAlchemyConsentRepository(session),
        working_days,
        outbox,
        sessions,
        access_state,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def request_data_export_use_case(
    session: AsyncSession = Depends(get_db),
    working_days: WorkingDayCalendarReader = Depends(get_working_day_calendar_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> RequestDataExportUseCase:
    return RequestDataExportUseCase(
        SqlAlchemyDataExportRepository(session),
        working_days,
        outbox,
        SqlAlchemyUnitOfWork(session),
    )


def get_data_export_use_case(
    session: AsyncSession = Depends(get_db),
) -> GetDataExportUseCase:
    return GetDataExportUseCase(SqlAlchemyDataExportRepository(session))


def get_data_export_download_use_case(
    session: AsyncSession = Depends(get_db),
    storage: ObjectStorage = Depends(get_object_storage),
) -> GetDataExportDownloadUseCase:
    return GetDataExportDownloadUseCase(SqlAlchemyDataExportRepository(session), storage)


def list_admin_users_use_case(
    session: AsyncSession = Depends(get_db),
    identities: IdentityReader = Depends(get_identity_reader),
    media: MediaReader = Depends(get_media_reader),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ListAdminUsersUseCase:
    return ListAdminUsersUseCase(
        SqlAlchemyAdminUserRepository(session), identities, media, events, memberships, audit
    )


def get_admin_user_use_case(
    session: AsyncSession = Depends(get_db),
    identities: IdentityReader = Depends(get_identity_reader),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    media: MediaReader = Depends(get_media_reader),
    organizer_stats: OrganizerEventStatsReader = Depends(get_organizer_event_stats_reader),
    attendance_stats: AttendanceStatsReader = Depends(get_attendance_stats_reader),
    reliabilities: ReliabilityReader = Depends(get_reliability_reader),
    open_matters: OpenMattersReader = Depends(get_open_matters_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> GetAdminUserUseCase:
    return GetAdminUserUseCase(
        SqlAlchemyAdminUserRepository(session),
        SqlAlchemyConsentRepository(session),
        identities,
        catalogs,
        media,
        organizer_stats,
        attendance_stats,
        reliabilities,
        open_matters,
        audit,
    )


def set_commercial_badge_use_case(
    session: AsyncSession = Depends(get_db),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> SetCommercialBadgeUseCase:
    return SetCommercialBadgeUseCase(
        SqlAlchemyAccountRepository(session),
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def list_age_reviews_use_case(session: AsyncSession = Depends(get_db)) -> ListAgeReviewsUseCase:
    return ListAgeReviewsUseCase(
        SqlAlchemyAdminAgeReviewRepository(session), SqlAlchemyAdminUserRepository(session)
    )


def decide_age_review_use_case(
    session: AsyncSession = Depends(get_db),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> DecideAgeReviewUseCase:
    return DecideAgeReviewUseCase(
        SqlAlchemyAdminAgeReviewRepository(session),
        SqlAlchemyAdminUserRepository(session),
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def create_legal_hold_use_case(
    session: AsyncSession = Depends(get_db),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> CreateLegalHoldUseCase:
    return CreateLegalHoldUseCase(
        SqlAlchemyAccountHoldRepository(session),
        SqlAlchemyLegalHoldRepository(session),
        SqlAlchemyAdminUserRepository(session),
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def release_legal_hold_use_case(
    session: AsyncSession = Depends(get_db),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ReleaseLegalHoldUseCase:
    return ReleaseLegalHoldUseCase(
        SqlAlchemyLegalHoldRepository(session),
        SqlAlchemyAdminUserRepository(session),
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def list_staff_accounts_use_case(
    session: AsyncSession = Depends(get_db),
    credentials: StaffCredentialReader = Depends(get_staff_credential_reader),
) -> ListStaffAccountsUseCase:
    return ListStaffAccountsUseCase(SqlAlchemyStaffAccountRepository(session), credentials)


def create_staff_account_use_case(
    session: AsyncSession = Depends(get_db),
    credentials: StaffCredentialService = Depends(get_staff_credential_service),
    links: SetupLinkBuilder = Depends(get_setup_link_builder),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> CreateStaffAccountUseCase:
    return CreateStaffAccountUseCase(
        SqlAlchemyStaffAccountRepository(session),
        credentials,
        links,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def change_staff_role_use_case(
    session: AsyncSession = Depends(get_db),
    reader: StaffCredentialReader = Depends(get_staff_credential_reader),
    access_state: AccessStateStore = Depends(get_access_state_store),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ChangeStaffRoleUseCase:
    return ChangeStaffRoleUseCase(
        SqlAlchemyStaffAccountRepository(session),
        reader,
        access_state,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def disable_staff_account_use_case(
    session: AsyncSession = Depends(get_db),
    credentials: StaffCredentialService = Depends(get_staff_credential_service),
    reader: StaffCredentialReader = Depends(get_staff_credential_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> DisableStaffAccountUseCase:
    return DisableStaffAccountUseCase(
        SqlAlchemyStaffAccountRepository(session),
        credentials,
        reader,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def enable_staff_account_use_case(
    session: AsyncSession = Depends(get_db),
    credentials: StaffCredentialService = Depends(get_staff_credential_service),
    reader: StaffCredentialReader = Depends(get_staff_credential_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> EnableStaffAccountUseCase:
    return EnableStaffAccountUseCase(
        SqlAlchemyStaffAccountRepository(session),
        credentials,
        reader,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def reissue_staff_setup_link_use_case(
    session: AsyncSession = Depends(get_db),
    credentials: StaffCredentialService = Depends(get_staff_credential_service),
    links: SetupLinkBuilder = Depends(get_setup_link_builder),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ReissueStaffSetupLinkUseCase:
    return ReissueStaffSetupLinkUseCase(
        SqlAlchemyStaffAccountRepository(session),
        credentials,
        links,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def revoke_staff_sessions_use_case(
    session: AsyncSession = Depends(get_db),
    credentials: StaffCredentialService = Depends(get_staff_credential_service),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> RevokeStaffSessionsUseCase:
    return RevokeStaffSessionsUseCase(
        SqlAlchemyStaffAccountRepository(session),
        credentials,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def create_data_subject_request_use_case(
    session: AsyncSession = Depends(get_db),
    challenges: PhoneChallengeService = Depends(get_phone_challenge_service),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> CreateDataSubjectRequestUseCase:
    return CreateDataSubjectRequestUseCase(
        SqlAlchemyAccountHoldRepository(session),
        SqlAlchemyDataSubjectRequestRepository(session),
        SqlAlchemyAdminUserRepository(session),
        challenges,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def verify_data_subject_request_use_case(
    session: AsyncSession = Depends(get_db),
    challenges: PhoneChallengeService = Depends(get_phone_challenge_service),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> VerifyDataSubjectRequestUseCase:
    return VerifyDataSubjectRequestUseCase(
        SqlAlchemyDataSubjectRequestRepository(session),
        SqlAlchemyAdminUserRepository(session),
        challenges,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def execute_data_subject_request_use_case(
    session: AsyncSession = Depends(get_db),
    working_days: WorkingDayCalendarReader = Depends(get_working_day_calendar_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    sessions: SessionService = Depends(get_session_service),
    access_state: AccessStateStore = Depends(get_access_state_store),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ExecuteDataSubjectRequestUseCase:
    return ExecuteDataSubjectRequestUseCase(
        SqlAlchemyAccountHoldRepository(session),
        SqlAlchemyAccountDeletionRepository(session),
        SqlAlchemyConsentRepository(session),
        SqlAlchemyDataExportRepository(session),
        SqlAlchemyDataSubjectRequestRepository(session),
        SqlAlchemyAdminUserRepository(session),
        working_days,
        outbox,
        sessions,
        access_state,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def list_data_subject_requests_use_case(
    session: AsyncSession = Depends(get_db),
) -> ListDataSubjectRequestsUseCase:
    return ListDataSubjectRequestsUseCase(
        SqlAlchemyAdminUserRepository(session), SqlAlchemyDataSubjectRequestRepository(session)
    )


def list_account_deletions_use_case(
    session: AsyncSession = Depends(get_db),
    working_days: WorkingDayCalendarReader = Depends(get_working_day_calendar_reader),
) -> ListAccountDeletionsUseCase:
    return ListAccountDeletionsUseCase(
        SqlAlchemyAdminDeletionRepository(session),
        SqlAlchemyAdminUserRepository(session),
        working_days,
    )


RegisterUserUseCaseDep = Annotated[RegisterUserUseCase, Depends(register_user_use_case)]
GetCurrentUserUseCaseDep = Annotated[GetCurrentUserUseCase, Depends(get_current_user_use_case)]
GetSettingsUseCaseDep = Annotated[GetSettingsUseCase, Depends(get_settings_use_case)]
UpdateSettingsUseCaseDep = Annotated[UpdateSettingsUseCase, Depends(update_settings_use_case)]
GetOwnProfileUseCaseDep = Annotated[GetOwnProfileUseCase, Depends(get_own_profile_use_case)]
UpdateOwnProfileUseCaseDep = Annotated[
    UpdateOwnProfileUseCase, Depends(update_own_profile_use_case)
]
SetAvatarUseCaseDep = Annotated[SetOwnPhotoUseCase, Depends(set_avatar_use_case)]
SetCoverUseCaseDep = Annotated[SetOwnPhotoUseCase, Depends(set_cover_use_case)]
RemoveAvatarUseCaseDep = Annotated[RemoveOwnPhotoUseCase, Depends(remove_avatar_use_case)]
RemoveCoverUseCaseDep = Annotated[RemoveOwnPhotoUseCase, Depends(remove_cover_use_case)]
SetCommercialStatusUseCaseDep = Annotated[
    SetCommercialStatusUseCase, Depends(set_commercial_status_use_case)
]
GetPublicProfileUseCaseDep = Annotated[
    GetPublicProfileUseCase, Depends(get_public_profile_use_case)
]
GetConsentsUseCaseDep = Annotated[GetConsentsUseCase, Depends(get_consents_use_case)]
RecordConsentUseCaseDep = Annotated[RecordConsentUseCase, Depends(record_consent_use_case)]
AcceptRiskAcknowledgmentUseCaseDep = Annotated[
    AcceptRiskAcknowledgmentUseCase, Depends(accept_risk_acknowledgment_use_case)
]
PreviewAccountDeletionUseCaseDep = Annotated[
    PreviewAccountDeletionUseCase, Depends(preview_account_deletion_use_case)
]
RequestAccountDeletionUseCaseDep = Annotated[
    RequestAccountDeletionUseCase, Depends(request_account_deletion_use_case)
]
RequestDataExportUseCaseDep = Annotated[
    RequestDataExportUseCase, Depends(request_data_export_use_case)
]
GetDataExportUseCaseDep = Annotated[GetDataExportUseCase, Depends(get_data_export_use_case)]
GetDataExportDownloadUseCaseDep = Annotated[
    GetDataExportDownloadUseCase, Depends(get_data_export_download_use_case)
]
ListAdminUsersUseCaseDep = Annotated[ListAdminUsersUseCase, Depends(list_admin_users_use_case)]
GetAdminUserUseCaseDep = Annotated[GetAdminUserUseCase, Depends(get_admin_user_use_case)]
SetCommercialBadgeUseCaseDep = Annotated[
    SetCommercialBadgeUseCase, Depends(set_commercial_badge_use_case)
]
ListAgeReviewsUseCaseDep = Annotated[ListAgeReviewsUseCase, Depends(list_age_reviews_use_case)]
DecideAgeReviewUseCaseDep = Annotated[DecideAgeReviewUseCase, Depends(decide_age_review_use_case)]
CreateLegalHoldUseCaseDep = Annotated[CreateLegalHoldUseCase, Depends(create_legal_hold_use_case)]
ReleaseLegalHoldUseCaseDep = Annotated[
    ReleaseLegalHoldUseCase, Depends(release_legal_hold_use_case)
]
ListStaffAccountsUseCaseDep = Annotated[
    ListStaffAccountsUseCase, Depends(list_staff_accounts_use_case)
]
CreateStaffAccountUseCaseDep = Annotated[
    CreateStaffAccountUseCase, Depends(create_staff_account_use_case)
]
ChangeStaffRoleUseCaseDep = Annotated[ChangeStaffRoleUseCase, Depends(change_staff_role_use_case)]
DisableStaffAccountUseCaseDep = Annotated[
    DisableStaffAccountUseCase, Depends(disable_staff_account_use_case)
]
EnableStaffAccountUseCaseDep = Annotated[
    EnableStaffAccountUseCase, Depends(enable_staff_account_use_case)
]
ReissueStaffSetupLinkUseCaseDep = Annotated[
    ReissueStaffSetupLinkUseCase, Depends(reissue_staff_setup_link_use_case)
]
RevokeStaffSessionsUseCaseDep = Annotated[
    RevokeStaffSessionsUseCase, Depends(revoke_staff_sessions_use_case)
]
CreateDataSubjectRequestUseCaseDep = Annotated[
    CreateDataSubjectRequestUseCase, Depends(create_data_subject_request_use_case)
]
VerifyDataSubjectRequestUseCaseDep = Annotated[
    VerifyDataSubjectRequestUseCase, Depends(verify_data_subject_request_use_case)
]
ExecuteDataSubjectRequestUseCaseDep = Annotated[
    ExecuteDataSubjectRequestUseCase, Depends(execute_data_subject_request_use_case)
]
ListDataSubjectRequestsUseCaseDep = Annotated[
    ListDataSubjectRequestsUseCase, Depends(list_data_subject_requests_use_case)
]
ListAccountDeletionsUseCaseDep = Annotated[
    ListAccountDeletionsUseCase, Depends(list_account_deletions_use_case)
]
