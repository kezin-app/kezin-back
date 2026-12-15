import re
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager
from functools import cache
from types import MappingProxyType

from fastapi import Depends, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.admin.setup_link import SetupLinkBuilder
from app.common.authorization.redis_store import RedisAccessStateStore
from app.common.authorization.repositories import (
    AccessStateStore,
)
from app.common.clock import utc_now
from app.common.contracts.account_merge import AccountMergeService
from app.common.contracts.accounts import AccountReader
from app.common.contracts.active_users import ActiveUserCountReader
from app.common.contracts.app_config import AppConfigReader
from app.common.contracts.attendance_metrics import AttendanceMetricsReader
from app.common.contracts.attendance_records import AttendanceRecordReader
from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.audit import AuditService
from app.common.contracts.automated_decisions import (
    AutomatedDecisionReader,
    AutomatedDecisionService,
)
from app.common.contracts.blocks import BlockReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.chat_messages import ChatMessageReader
from app.common.contracts.chat_unread import ChatUnreadReader
from app.common.contracts.consents import ConsentStatusReader
from app.common.contracts.eligibility import (
    OrganizerEligibilityReader,
    ParticipantEligibilityReader,
)
from app.common.contracts.event_activity import EventActivityReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_join_rights import EventJoinRightReader, PrivateLinkUseService
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.feed_preferences import FeedPreferencesReader
from app.common.contracts.identity import IdentityReader, RegistrationIdentityService
from app.common.contracts.incident_notices import IncidentNoticeService
from app.common.contracts.invitation_files import InvitationAdminReader
from app.common.contracts.legal_documents import (
    LEGAL_DOCUMENTS_EVENTS,
    LegalDocumentVersionReader,
)
from app.common.contracts.media import MediaAttachmentService, MediaReader
from app.common.contracts.moderation_restrictions import ModerationRestrictionReader
from app.common.contracts.moderation_targets import ModerationTargetReader
from app.common.contracts.open_matters import OpenMattersReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.contracts.people import PersonReader
from app.common.contracts.personal_data_export import PersonalDataExportProvider
from app.common.contracts.phone_challenge import PhoneChallengeService
from app.common.contracts.place_catalog import PlaceCatalogReader
from app.common.contracts.reliability import ReliabilityReader
from app.common.contracts.scanner_join import ScannerJoinService
from app.common.contracts.sessions import SessionService
from app.common.contracts.staff_alerts import StaffAlertService
from app.common.contracts.staff_credentials import StaffCredentialReader, StaffCredentialService
from app.common.contracts.text_screening import TextScreeningService
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.events.envelope import EventDefinition
from app.common.events.jobs import JobDefinition
from app.common.events.outbox import EventOutbox
from app.common.events.registry import EventRegistry, SubscriberRegistry
from app.common.events.subscriber import Subscriber
from app.common.idempotency.store import delete_for_principal
from app.common.integrations.email import EmailProvider
from app.common.integrations.geocoding import GeocodingProvider
from app.common.integrations.push import PushProvider
from app.common.integrations.sms import SmsProvider
from app.core.config import get_settings
from app.core.database import SqlAlchemyUnitOfWork, create_engine, create_session_maker, get_db
from app.core.integrations.providers import (
    build_email_provider,
    build_geocoding_provider,
    build_push_provider,
    build_sms_provider,
)
from app.core.logging import get_request_id
from app.core.outbox.store import OutboxStore
from app.core.redis import WorkerAccessStateStore, get_redis, get_worker_redis
from app.core.security import get_identifier_hasher
from app.core.storage import ObjectStorage, WorkerObjectStorage, get_object_storage
from app.modules.analytics.application.jobs import count_kz_users_job, recalculate_metrics_job
from app.modules.analytics.application.subscribers.attend import attend_subscribers
from app.modules.analytics.application.subscribers.metrics import metrics_subscribers
from app.modules.analytics.infrastructure.persistence.sqlalchemy_daily_counter_repository import (  # noqa: E501
    SqlAlchemyDailyCounterRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_event_metric_repository import (
    SqlAlchemyEventMetricRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_kz_count_repository import (
    SqlAlchemyKzCountRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_metrics_state_repository import (
    SqlAlchemyMetricsStateRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_weekly_metric_repository import (
    SqlAlchemyWeeklyMetricRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAppParameterRepository,
    SqlAlchemyWorkingCalendarRepository,
)
from app.modules.app_configs.public.app_config_reader import AppConfigsAppConfigReader
from app.modules.app_configs.public.working_day_calendar_reader import (
    AppConfigsWorkingDayCalendarReader,
)
from app.modules.attendances.application.jobs import (
    create_author_record_job,
    evaluate_recording_job,
    sweep_job,
)
from app.modules.attendances.application.subscribers import event_lifecycle_subscribers
from app.modules.attendances.domain.events import ATTENDANCES_EVENTS
from app.modules.attendances.infrastructure.persistence.sqlalchemy_attendance_record_repository import (
    SqlAlchemyAttendanceRecordRepository,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_event_state_repository import (
    SqlAlchemyAttendanceEventStateRepository,
)
from app.modules.attendances.public.attendance_metrics_reader import (
    AttendancesAttendanceMetricsReader,
)
from app.modules.attendances.public.attendance_record_reader import (
    AttendancesAttendanceRecordReader,
)
from app.modules.attendances.public.attendance_stats_reader import (
    AttendancesAttendanceStatsReader,
)
from app.modules.attendances.public.personal_data_export_reader import (
    AttendancesPersonalDataExportReader,
)
from app.modules.audits.application.jobs import purge_access_log_job, verify_chain_job
from app.modules.audits.application.subscribers import (
    record_staff_lockout_subscriber,
    record_staff_sign_in_subscriber,
    record_system_moderation_action_subscriber,
)
from app.modules.audits.domain.events import AUDITS_EVENTS
from app.modules.audits.infrastructure.persistence.sqlalchemy_audit_access_repository import (
    SqlAlchemyAuditAccessRepository,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_audit_action_repository import (
    SqlAlchemyAuditActionRepository,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_audit_chain_repository import (
    SqlAlchemyAuditChainRepository,
)
from app.modules.audits.public.audit_service import AuditsAuditService
from app.modules.auth.application.jobs import (
    expire_staff_setup_tokens_job,
    purge_activity_days_job,
    purge_expired_sessions_job,
)
from app.modules.auth.application.subscribers import erase_deleted_user_subscriber
from app.modules.auth.domain.events import AUTH_EVENTS
from app.modules.auth.domain.interfaces.integrations import (
    AccessTokenSigner,
    CommonPasswordProvider,
    RefreshTokenGenerator,
    StaffPasswordHasher,
)
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.interfaces.stores import (
    PhoneChallengeStore,
    RegistrationTokenStore,
    StaffActivityStore,
    UnknownEmailAttemptStore,
)
from app.modules.auth.domain.rules.staff_sign_in import STAFF_ACCESS_TOKEN_MINUTES
from app.modules.auth.infrastructure.integrations.bcrypt_staff_password_hasher import (
    BcryptStaffPasswordHasher,
)
from app.modules.auth.infrastructure.integrations.file_common_password_provider import (
    FileCommonPasswordProvider,
    read_common_passwords,
)
from app.modules.auth.infrastructure.integrations.hmac_otp_code_hasher import HmacOtpCodeHasher
from app.modules.auth.infrastructure.integrations.jwt_access_token_signer import (
    JwtAccessTokenSigner,
)
from app.modules.auth.infrastructure.integrations.opaque_refresh_token_generator import (
    OpaqueRefreshTokenGenerator,
)
from app.modules.auth.infrastructure.integrations.opaque_registration_token_generator import (
    OpaqueRegistrationTokenGenerator,
)
from app.modules.auth.infrastructure.integrations.opaque_setup_token_generator import (
    OpaqueSetupTokenGenerator,
)
from app.modules.auth.infrastructure.integrations.secrets_otp_code_generator import (
    generate_otp_code,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)
from app.modules.auth.infrastructure.redis.redis_phone_challenge_store import (
    RedisPhoneChallengeStore,
)
from app.modules.auth.infrastructure.redis.redis_registration_token_store import (
    RedisRegistrationTokenStore,
)
from app.modules.auth.infrastructure.redis.redis_staff_activity_store import (
    RedisStaffActivityStore,
)
from app.modules.auth.infrastructure.redis.redis_unknown_email_attempt_store import (
    RedisUnknownEmailAttemptStore,
)
from app.modules.auth.public.access_token_service import AuthAccessTokenService
from app.modules.auth.public.active_user_count_reader import AuthActiveUserCountReader
from app.modules.auth.public.identity_reader import AuthIdentityReader
from app.modules.auth.public.phone_challenge_service import AuthPhoneChallengeService
from app.modules.auth.public.registration_identity_service import (
    AuthRegistrationIdentityService,
)
from app.modules.auth.public.session_service import AuthSessionService
from app.modules.auth.public.staff_credential_reader import AuthStaffCredentialReader
from app.modules.auth.public.staff_credential_service import AuthStaffCredentialService
from app.modules.blocks.application.subscribers import (
    move_merged_blocks_subscriber,
    remove_user_blocks_subscriber,
)
from app.modules.blocks.domain.events import BLOCKS_EVENTS
from app.modules.blocks.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyBlockRepository,
)
from app.modules.blocks.public.block_reader import BlocksBlockReader
from app.modules.catalogs.public.catalog_reader import CatalogsCatalogReader
from app.modules.chats.application.jobs import close_chats_job
from app.modules.chats.application.subscribers import (
    ModerationDeps,
    RealtimeReactionDeps,
    chat_lifecycle_subscribers,
    erasure_subscribers,
    message_moderation_subscribers,
    realtime_reaction_subscribers,
    state_frames_for,
)
from app.modules.chats.domain.events import CHATS_EVENTS
from app.modules.chats.infrastructure.persistence.sqlalchemy_chat_message_repository import (
    SqlAlchemyChatMessageRepository,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_message_moderation_repository import (
    SqlAlchemyMessageModerationRepository,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyChatRepository,
)
from app.modules.chats.infrastructure.redis.redis_chat_realtime_store import (
    RedisChatRealtimeStore,
)
from app.modules.chats.public.chat_message_reader import ChatsChatMessageReader
from app.modules.chats.public.chat_unread_reader import ChatsChatUnreadReader
from app.modules.chats.public.message_moderation_target_reader import (
    ChatsMessageModerationTargetReader,
)
from app.modules.chats.public.personal_data_export_reader import ChatsPersonalDataExportReader
from app.modules.events.application.jobs import (
    auto_approve_overdue_reviews_job,
    complete_finished_job,
    emit_started_job,
)
from app.modules.events.application.subscribers import (
    apply_media_hidden_subscriber,
    apply_media_rejected_subscriber,
    apply_moderation_action_subscriber,
    apply_owner_status_subscriber,
    cancel_events_of_deleted_user_subscriber,
    count_leave_after_change_subscriber,
    recheck_place_hours_subscriber,
    revert_moderation_action_subscriber,
)
from app.modules.events.domain.events import EVENTS_EVENTS
from app.modules.events.infrastructure.persistence.sqlalchemy_event_lifecycle_repository import (
    SqlAlchemyEventLifecycleRepository,
)
from app.modules.events.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyEventRepository,
)
from app.modules.events.public.event_activity_reader import EventsEventActivityReader
from app.modules.events.public.event_reader import EventsEventReader
from app.modules.events.public.moderation_target_reader import EventsModerationTargetReader
from app.modules.events.public.organizer_event_stats_reader import (
    EventsOrganizerEventStatsReader,
)
from app.modules.events.public.personal_data_export_service import (
    EventsPersonalDataExportService,
)
from app.modules.incidents.application.jobs import (
    erase_notice_recipients_job,
    flag_deadlines_job,
)
from app.modules.incidents.domain.events import INCIDENTS_EVENTS
from app.modules.incidents.infrastructure.persistence.sqlalchemy_deadline_repository import (
    SqlAlchemyIncidentDeadlineRepository,
)
from app.modules.incidents.infrastructure.persistence.sqlalchemy_notice_recipient_repository import (
    SqlAlchemyNoticeRecipientRepository,
)
from app.modules.invitations.application.jobs import expire_links_at_start_job
from app.modules.invitations.application.subscribers import (
    accept_on_join_subscriber,
    cooldown_projection_subscribers,
    erasure_and_block_subscribers,
    expire_on_cancelled_subscriber,
    mark_reported_subscriber,
    request_expiry_on_changed_subscriber,
    request_expiry_on_published_subscriber,
)
from app.modules.invitations.domain.events import INVITATIONS_EVENTS
from app.modules.invitations.infrastructure.persistence.sqlalchemy_invitation_repository import (
    SqlAlchemyInvitationCooldownRepository,
    SqlAlchemyInvitationRepository,
)
from app.modules.invitations.infrastructure.persistence.sqlalchemy_private_link_repository import (
    SqlAlchemyPrivateLinkRepository,
)
from app.modules.invitations.public.event_join_right_reader import InvitationsEventJoinRightReader
from app.modules.invitations.public.invitation_admin_reader import (
    InvitationsInvitationAdminReader,
)
from app.modules.invitations.public.invitation_moderation_target_reader import (
    InvitationsModerationTargetReader,
)
from app.modules.invitations.public.private_link_use_service import (
    InvitationsPrivateLinkUseService,
)
from app.modules.legal_documents.application.jobs import activate_due_versions_job
from app.modules.legal_documents.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyLegalDocumentActivationRepository,
    SqlAlchemyLegalDocumentRepository,
)
from app.modules.legal_documents.public.legal_document_version_reader import (
    LegalDocumentsVersionReader,
)
from app.modules.media.application.jobs import (
    purge_abandoned_uploads_job,
    purge_orphans_job,
    purge_removed_job,
    restrict_file_job,
)
from app.modules.media.application.subscribers import (
    erase_user_media_subscriber,
    hide_on_moderation_subscriber,
    purge_released_hold_subscriber,
    release_case_media_subscriber,
    remove_on_finalize_subscriber,
    restore_on_revert_subscriber,
)
from app.modules.media.domain.events import MEDIA_EVENTS
from app.modules.media.domain.interfaces.integrations import MediaFileStorageSource
from app.modules.media.infrastructure.integrations.logging_cdn_purger import LoggingCdnPurger
from app.modules.media.infrastructure.integrations.s3_image_url_signer import S3ImageUrlSigner
from app.modules.media.infrastructure.integrations.s3_media_file_source import S3MediaFileSource
from app.modules.media.infrastructure.persistence.sqlalchemy_media_attachment_repository import (
    SqlAlchemyMediaAttachmentRepository,
)
from app.modules.media.infrastructure.persistence.sqlalchemy_media_object_repository import (
    SqlAlchemyMediaObjectRepository,
)
from app.modules.media.infrastructure.persistence.sqlalchemy_media_purge_repository import (
    SqlAlchemyMediaPurgeRepository,
)
from app.modules.media.public.attachment_service import (
    MediaAttachmentService as MediaAttachmentServiceImpl,
)
from app.modules.media.public.image_reader import MediaImageReader
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.jobs import build_notification_jobs
from app.modules.notifications.application.subscribers import build_notification_subscribers
from app.modules.notifications.domain.interfaces.integrations import PushTokenCipher
from app.modules.notifications.infrastructure.integrations.aes_gcm_push_token_cipher import (
    AesGcmPushTokenCipher,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_check_off_schedule_repository import (
    SqlAlchemyCheckOffScheduleRepository,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_delivery_repository import (
    SqlAlchemyDeliveryRepository,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_notification_repository import (
    SqlAlchemyNotificationRepository,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_push_token_repository import (
    SqlAlchemyPushTokenRepository,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_setting_repository import (
    SqlAlchemySettingRepository,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_staff_alert_repository import (
    SqlAlchemyStaffAlertRepository,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_staff_push_token_repository import (
    SqlAlchemyStaffPushTokenRepository,
)
from app.modules.notifications.public.incident_notice_service import (
    NotificationsIncidentNoticeService,
)
from app.modules.notifications.public.staff_alert_service import NotificationsStaffAlertService
from app.modules.participations.application.jobs import (
    process_event_start_job,
    promote_waitlist_job,
    recalculate_reliability_job,
    sweep_event_starts_job,
)
from app.modules.participations.application.subscribers import (
    account_and_block_subscribers,
    event_terms_subscribers,
    reliability_subscribers,
    restriction_projection_subscribers,
)
from app.modules.participations.domain.events import PARTICIPATIONS_EVENTS
from app.modules.participations.infrastructure.persistence.sqlalchemy_reliability_repository import (
    SqlAlchemyReliabilityRepository,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyParticipationRepository,
)
from app.modules.participations.public.event_membership_reader import (
    ParticipationsEventMembershipReader,
)
from app.modules.participations.public.participation_terms_service import (
    ParticipationsTermsService,
)
from app.modules.participations.public.personal_data_export_reader import (
    ParticipationsPersonalDataExportReader,
)
from app.modules.participations.public.reliability_reader import (
    ParticipationsReliabilityReader,
)
from app.modules.participations.public.scanner_join_service import (
    ParticipationsScannerJoinService,
)
from app.modules.places.domain.events import PLACES_EVENTS
from app.modules.places.public.place_catalog_reader import PlacesPlaceCatalogReader
from app.modules.plans.application.dto import PlansDeps
from app.modules.plans.application.jobs import build_plans_jobs
from app.modules.plans.application.subscribers import build_plans_subscribers
from app.modules.plans.domain.events import PLANS_EVENTS
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_item_repository import (
    SqlAlchemyPlanItemRepository,
)
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_reminder_repository import (
    SqlAlchemyPlanReminderRepository,
)
from app.modules.reports.application.jobs import (
    close_answered_cases_job,
    dispatch_moderation_actions_job,
    expire_automated_decisions_job,
    finalize_photo_decisions_job,
    flag_case_deadlines_job,
    purge_retained_cases_job,
)
from app.modules.reports.application.subscribers import (
    event_review_subscribers,
    reattribute_merged_cases_subscriber,
    reload_stop_words_subscriber,
)
from app.modules.reports.domain.events import REPORTS_EVENTS
from app.modules.reports.domain.rules.moderation_target_registry import (
    build_moderation_target_registry,
)
from app.modules.reports.infrastructure.integrations.memory_stop_word_cache import (
    MemoryStopWordCache,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_automated_decision_repository import (
    SqlAlchemyAutomatedDecisionRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_case_closing_repository import (
    SqlAlchemyCaseClosingRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_case_number_repository import (
    SqlAlchemyCaseNumberRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_deadline_repository import (
    SqlAlchemyDeadlineRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_event_review_repository import (
    SqlAlchemyEventReviewRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_merge_repository import (
    SqlAlchemyMergeRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_moderation_action_repository import (
    SqlAlchemyModerationActionRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_report_case_repository import (
    SqlAlchemyReportCaseRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_retention_repository import (
    SqlAlchemyRetentionRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_stop_word_repository import (
    SqlAlchemyStopWordRepository,
)
from app.modules.reports.public.automated_decision_reader import ReportsAutomatedDecisionReader
from app.modules.reports.public.automated_decision_service import ReportsAutomatedDecisionService
from app.modules.reports.public.moderation_restriction_reader import (
    ReportsModerationRestrictionReader,
)
from app.modules.reports.public.open_matters_reader import ReportsOpenMattersReader
from app.modules.reports.public.personal_data_export_reader import (
    ReportsPersonalDataExportReader,
)
from app.modules.reports.public.text_screening_service import ReportsTextScreeningService
from app.modules.requests.application.jobs import purge_completed_job
from app.modules.requests.application.subscribers import (
    export_subscribers,
    join_request_subscribers,
    lifecycle_subscribers,
    reports_subscribers,
)
from app.modules.requests.infrastructure.persistence.sqlalchemy_request_projection_repository import (
    SqlAlchemyRequestProjectionRepository,
)
from app.modules.users.application.jobs import (
    build_data_export_job,
    expire_data_exports_job,
    expire_identity_flags_job,
    process_account_deletions_job,
    release_held_scopes_job,
)
from app.modules.users.application.subscribers import (
    apply_moderation_hold_subscriber,
    delete_on_age_check_subscribers,
    release_ended_hold_subscriber,
    release_reverted_hold_subscriber,
    reset_marketing_consents_subscriber,
)
from app.modules.users.domain.events import USERS_EVENTS
from app.modules.users.domain.interfaces.integrations import DataExportStorageSource
from app.modules.users.infrastructure.persistence.sqlalchemy_account_deletion_repository import (
    SqlAlchemyAccountDeletionRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_account_hold_repository import (
    SqlAlchemyAccountHoldRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_consent_repository import (
    SqlAlchemyConsentRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_data_export_repository import (
    SqlAlchemyDataExportRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_identity_flag_repository import (
    SqlAlchemyIdentityFlagRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_moderation_target_repository import (
    SqlAlchemyModerationTargetRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_people_repository import (
    SqlAlchemyPeopleRepository,
)
from app.modules.users.public.account_merge_service import UsersAccountMergeService
from app.modules.users.public.account_reader import UsersAccountReader
from app.modules.users.public.consent_status_reader import UsersConsentStatusReader
from app.modules.users.public.feed_preferences_reader import UsersFeedPreferencesReader
from app.modules.users.public.moderation_target_reader import UsersModerationTargetReader
from app.modules.users.public.organizer_eligibility_reader import UsersOrganizerEligibilityReader
from app.modules.users.public.participant_eligibility_reader import (
    UsersParticipantEligibilityReader,
)
from app.modules.users.public.person_reader import UsersPersonReader


def get_auth_repository(session: AsyncSession = Depends(get_db)) -> AuthRepository:
    return SqlAlchemyAuthRepository(session)


def get_access_state_store(redis: Redis = Depends(get_redis)) -> AccessStateStore:
    return RedisAccessStateStore(
        redis, ttl_seconds=get_settings().auth_access_state_cache_ttl_seconds
    )


def get_access_token_signer() -> AccessTokenSigner:
    settings = get_settings()
    return JwtAccessTokenSigner(
        secret=settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
        access_expire_minutes=settings.access_token_expire_minutes,
    )


def get_refresh_token_generator() -> RefreshTokenGenerator:
    return OpaqueRefreshTokenGenerator()


# Cross-module ports (AD-3), Protocols in `app/common/contracts`. `AccountReader` and
# `AccountMergeService` are the users implementations over account holds (AD-10) and
# `PersonReader` the users reader over profiles; `ConsentStatusReader` reads the consent records
# and the eligibility readers the account, auth's phone state and the acknowledgments. Readers
# are built per request over the request session; writing ports take the caller's session as an
# argument.
def get_account_reader(session: AsyncSession = Depends(get_db)) -> AccountReader:
    return UsersAccountReader(session)


# Consumer: events (personalized feed, BRQ-03 S1.2, S2.3); `mode` is the settings' feed mode.
def get_feed_preferences_reader(session: AsyncSession = Depends(get_db)) -> FeedPreferencesReader:
    return UsersFeedPreferencesReader(session)


# Owner: catalogs. Consumers: users, geo, and later places and events (read per request).
def get_catalog_reader(session: AsyncSession = Depends(get_db)) -> CatalogReader:
    return CatalogsCatalogReader(session)


# Owner: events (epic 14). Consumers: catalogs (popular categories), places (upcoming count).
def get_event_activity_reader(session: AsyncSession = Depends(get_db)) -> EventActivityReader:
    return EventsEventActivityReader(SqlAlchemyEventRepository(session))


# Owner: places. Consumers: events (place pick, card, availability warning, A20 re-check).
def get_place_catalog_reader(session: AsyncSession = Depends(get_db)) -> PlaceCatalogReader:
    return PlacesPlaceCatalogReader(session)


# Ports users consumes from owners that are not built yet (users-design.md, interim owner
# adapters). Each is bound to an `INTERIM (epic 3)` adapter in the users module that answers
# truthfully for a module that does not exist; the owner's epic rebinds the port here.


# Owner: legal_documents. Built per request over the request session.
def get_legal_document_version_reader(
    session: AsyncSession = Depends(get_db),
) -> LegalDocumentVersionReader:
    return LegalDocumentsVersionReader(SqlAlchemyLegalDocumentRepository(session))


# One list of active stop words per process (reports.md §2.9): the API process re-checks the table
# every 30 seconds, the worker reloads it on `reports.stop_word.changed`.
_STOP_WORD_CACHE = MemoryStopWordCache()


# Owner: reports. The admin stop-word edits drop the list of the process that made them.
def get_stop_word_cache() -> MemoryStopWordCache:
    return _STOP_WORD_CACHE


# Owner: reports. Consumers: users (display names), events (titles, descriptions, captions).
def get_text_screening_service(
    session: AsyncSession = Depends(get_db),
) -> TextScreeningService:
    return ReportsTextScreeningService(session, SqlAlchemyStopWordRepository, _STOP_WORD_CACHE)


@asynccontextmanager
async def _own_session() -> AsyncIterator[AsyncSession]:
    """A session of its own for a port that has no caller session (a job's reader, the export
    provider). One short-lived engine per call: these run rarely, and an engine must not outlive
    the event loop that made it."""
    settings = get_settings()
    engine = create_engine(
        settings.database_url_async, connect_timeout=settings.database_connect_timeout, pool_size=1
    )
    try:
        async with create_session_maker(engine)() as session:
            yield session
    finally:
        await engine.dispose()


@asynccontextmanager
async def _given(session: AsyncSession) -> AsyncIterator[AsyncSession]:
    yield session


# Owner: reports. Consumer: users (held scopes of an erasure). The API variant reads on the
# request session; the jobs of users have no session and take the worker variant.
def get_open_matters_reader(session: AsyncSession = Depends(get_db)) -> OpenMattersReader:
    return ReportsOpenMattersReader(lambda: _given(session))


def get_worker_open_matters_reader() -> OpenMattersReader:
    return ReportsOpenMattersReader(_own_session)


# Owner: reports. Consumer: users (the restriction reason and appeal state of the own profile).
def get_automated_decision_reader(
    session: AsyncSession = Depends(get_db),
) -> AutomatedDecisionReader:
    return ReportsAutomatedDecisionReader(session, SqlAlchemyAutomatedDecisionRepository)


# Owner: reports. Consumer: participations (reliability restriction record and metric recovery).
# A writing port: it takes the caller's session in every call and never commits.
def get_automated_decision_service() -> AutomatedDecisionService:
    events = build_event_registry()
    return ReportsAutomatedDecisionService(
        decisions_for=SqlAlchemyAutomatedDecisionRepository,
        cases_for=SqlAlchemyCaseClosingRepository,
        outbox_for=lambda session: OutboxStore(session, events),
        media=get_worker_media_attachment_service(),
    )


# Owner: blocks. Consumers: users, and later events, participations, invitations, chats and
# notifications. Built per request over the request session; one-directional (blocks.md §1.1).
def get_block_reader(session: AsyncSession = Depends(get_db)) -> BlockReader:
    return BlocksBlockReader(session)


# Owner: events (epic 14). Consumer: users (profile stats).
def get_organizer_event_stats_reader(
    session: AsyncSession = Depends(get_db),
) -> OrganizerEventStatsReader:
    return EventsOrganizerEventStatsReader(SqlAlchemyEventRepository(session))


# Owner: participations (epic 15). Consumer: users (own ReliabilityCard and the staff user view).
def get_reliability_reader(session: AsyncSession = Depends(get_db)) -> ReliabilityReader:
    return ParticipationsReliabilityReader(SqlAlchemyReliabilityRepository(session))


# Owner: attendances (epic 17). Consumers: users (profile stats), events (organizer block).
def get_attendance_stats_reader(
    session: AsyncSession = Depends(get_db),
) -> AttendanceStatsReader:
    return AttendancesAttendanceStatsReader(session)


# Owner: attendances (epic 17). Consumer: analytics (daily reconciliation and backfill).
def get_attendance_metrics_reader(
    session: AsyncSession = Depends(get_db),
) -> AttendanceMetricsReader:
    return AttendancesAttendanceMetricsReader(session)


def get_media_reader(
    session: AsyncSession = Depends(get_db),
    storage: ObjectStorage = Depends(get_object_storage),
) -> MediaReader:
    return MediaImageReader(
        SqlAlchemyMediaObjectRepository(session),
        S3ImageUrlSigner(storage),
        get_settings().media_cdn_base_url,
    )


def get_media_attachment_service(
    storage: ObjectStorage = Depends(get_object_storage),
) -> MediaAttachmentService:
    return MediaAttachmentServiceImpl(
        repository_for=SqlAlchemyMediaAttachmentRepository,
        signer=S3ImageUrlSigner(storage),
        cdn_base_url=get_settings().media_cdn_base_url,
    )


# The users `PersonReader` resolves the avatars of its person references through `MediaReader`.
def get_person_reader(
    session: AsyncSession = Depends(get_db),
    media: MediaReader = Depends(get_media_reader),
) -> PersonReader:
    return UsersPersonReader(SqlAlchemyPeopleRepository(session), media)


# Owner: app_configs. Built over a session; the worker passes the session of the job or the
# subscriber it runs in.
def get_working_day_calendar_reader(
    session: AsyncSession = Depends(get_db),
) -> WorkingDayCalendarReader:
    return AppConfigsWorkingDayCalendarReader(SqlAlchemyWorkingCalendarRepository(session))


# Owner: app_configs. Consumer: events (`events.pilot_pre_review_enabled`).
def get_app_config_reader(session: AsyncSession = Depends(get_db)) -> AppConfigReader:
    return AppConfigsAppConfigReader(SqlAlchemyAppParameterRepository(session))


# Owner: participations (epic 15, `participations.md` §5.1). Consumers: events (address
# visibility, counts, join availability), users (deletion preview), reports and the other readers
# of a user's relation to an event. `EventReader` reads this reader too, so the ports this reader
# needs are built lazily over the same session.
def event_membership_reader_for(session: AsyncSession) -> EventMembershipReader:
    return ParticipationsEventMembershipReader(
        SqlAlchemyParticipationRepository(session),
        events_for=lambda: event_reader_for(session),
        eligibility_for=lambda: UsersParticipantEligibilityReader(
            session,
            AuthIdentityReader(session, get_identifier_hasher()),
            LegalDocumentsVersionReader(SqlAlchemyLegalDocumentRepository(session)),
        ),
        blocks_for=lambda: BlocksBlockReader(session),
        join_rights_for=lambda: InvitationsEventJoinRightReader(
            session,
            event_reader_for(session),
            SqlAlchemyInvitationRepository,
            SqlAlchemyPrivateLinkRepository,
        ),
    )


def get_event_membership_reader(
    session: AsyncSession = Depends(get_db),
) -> EventMembershipReader:
    return event_membership_reader_for(session)


# Owner: participations (epic 15, `participations.md` §5.2). Consumer: events (publish, resume,
# edit, unpublish, hide, cancel). A writing port: it takes the caller's session on each call and
# writes its job requests to that session's outbox.
@cache
def _participation_terms_event_registry() -> EventRegistry:
    return build_event_registry()


def get_participation_terms_service() -> ParticipationTermsService:
    return ParticipationsTermsService(
        SqlAlchemyParticipationRepository,
        lambda session: OutboxStore(session, _participation_terms_event_registry()),
    )


# Owner: events (epic 14). Consumers: users (deletion preview, staff search), participations,
# attendances, invitations, chats, plans, notifications, requests and analytics. Reads the events
# tables; the cover comes from `MediaReader`, the place name from `PlaceCatalogReader` and the
# address visibility from `EventMembershipReader`.
def get_event_reader(
    session: AsyncSession = Depends(get_db),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    media: MediaReader = Depends(get_media_reader),
    places: PlaceCatalogReader = Depends(get_place_catalog_reader),
) -> EventReader:
    return EventsEventReader(SqlAlchemyEventRepository(session), memberships, media, places)


def event_reader_for(session: AsyncSession) -> EventReader:
    """`EventReader` over a given session, for subscribers, jobs and writing ports that run
    outside a request (no request-scoped storage client): covers use the CDN URL and nothing is
    signed."""
    return EventsEventReader(
        SqlAlchemyEventRepository(session),
        get_event_membership_reader(session),
        MediaImageReader(
            SqlAlchemyMediaObjectRepository(session),
            _WorkerImageUrlSigner(),
            get_settings().media_cdn_base_url,
        ),
        get_place_catalog_reader(session),
    )


# Owner: reports. Consumer: events (organizing restriction).
def get_moderation_restriction_reader(
    session: AsyncSession = Depends(get_db),
) -> ModerationRestrictionReader:
    return ReportsModerationRestrictionReader(session)


# Owner: invitations (epic 16), bound to the real reader over the request session; it replaces
# the events `INTERIM (epic 14)` `NoJoinRightReader`. `PrivateLinkUseService` is a writing port
# for participations: it takes the caller's session on each call.
def get_event_join_right_reader(
    session: AsyncSession = Depends(get_db), events: EventReader = Depends(get_event_reader)
) -> EventJoinRightReader:
    return InvitationsEventJoinRightReader(
        session, events, SqlAlchemyInvitationRepository, SqlAlchemyPrivateLinkRepository
    )


def get_private_link_use_service() -> PrivateLinkUseService:
    return InvitationsPrivateLinkUseService(SqlAlchemyPrivateLinkRepository, event_reader_for)


# Owner: attendances (epic 17). Consumers: events (organizer view), plans, notifications (N15).
def get_attendance_record_reader(
    session: AsyncSession = Depends(get_db),
) -> AttendanceRecordReader:
    return AttendancesAttendanceRecordReader(session)


# Owner: chats (epic 19). Consumer: plans (the chat entry and unread count of My events and the
# tab badge). Reads the chats tables over the caller's session; blocked authors through blocks.
def get_chat_unread_reader(session: AsyncSession = Depends(get_db)) -> ChatUnreadReader:
    return ChatsChatUnreadReader(SqlAlchemyChatRepository(session), BlocksBlockReader(session))


# Owner: participations (epic 15, `_ports.md` ScannerJoinService). Consumer: attendances (scanner
# join, BRQ-05 A13). `check` reads over the session it is built on; `join_and_confirm` is a writing
# port on the caller's session, whose outbox carries the two events.
def scanner_join_service_for(session: AsyncSession) -> ScannerJoinService:
    return ParticipationsScannerJoinService(
        session,
        participations_for=SqlAlchemyParticipationRepository,
        events_for=event_reader_for,
        eligibility_for=lambda on: UsersParticipantEligibilityReader(
            on,
            AuthIdentityReader(on, get_identifier_hasher()),
            LegalDocumentsVersionReader(SqlAlchemyLegalDocumentRepository(on)),
        ),
        blocks_for=BlocksBlockReader,
        join_rights_for=lambda on: InvitationsEventJoinRightReader(
            on,
            event_reader_for(on),
            SqlAlchemyInvitationRepository,
            SqlAlchemyPrivateLinkRepository,
        ),
        outbox_for=lambda on: OutboxStore(on, _participation_terms_event_registry()),
    )


def get_scanner_join_service(session: AsyncSession = Depends(get_db)) -> ScannerJoinService:
    return scanner_join_service_for(session)


# Owner: audits. A writing port: it takes the caller's session as an argument, so the entry and
# the caller's business write commit or roll back together. The worker builds it with its own
# registry (`build_audit_service`).
_STORABLE_REQUEST_ID = re.compile(r"[A-Za-z0-9._:-]{1,64}")


def _current_request_id() -> str | None:
    request_id = get_request_id()
    if request_id == "-" or _STORABLE_REQUEST_ID.fullmatch(request_id) is None:
        return None
    return request_id


def build_audit_service(events: EventRegistry) -> AuditService:
    return AuditsAuditService(
        action_repository_for=SqlAlchemyAuditActionRepository,
        access_repository_for=SqlAlchemyAuditAccessRepository,
        outbox_for=lambda session: OutboxStore(session, events),
        request_id=_current_request_id,
    )


def get_audit_service(request: Request) -> AuditService:
    return build_audit_service(request.app.state.event_registry)


# Owner: notifications (story 20-12). Consumers: users, reports, audits, analytics, incidents.
# A writing port: it takes the caller's session as an argument and never commits. The event
# registry gives its outbox the job requests it writes (e-mail, web push).
def get_staff_alert_service() -> StaffAlertService:
    events = build_event_registry()
    return NotificationsStaffAlertService(
        staff_alerts_for=SqlAlchemyStaffAlertRepository,
        outbox_for=lambda session: OutboxStore(session, events),
    )


# Owner: notifications (story 20-12). Consumer: incidents (epic 23, user notice of BRQ-13 S5
# step 3). A writing port over the caller's session; never commits.
def get_incident_notice_service() -> IncidentNoticeService:
    events = build_event_registry()
    return NotificationsIncidentNoticeService(
        notifications_for=SqlAlchemyNotificationRepository,
        accounts_for=UsersAccountReader,
        outbox_for=lambda session: OutboxStore(session, events),
    )


# Ports reports consumes from the other owners (reports-design.md, story 10-2): events (epic 14)
# `event` and `photo` targets, chats (epic 19) `message` target and `ChatMessageReader`,
# invitations (epic 16) `invitation` target and `InvitationAdminReader`, media (epic 8)
# `MediaAttachmentService`. The `ModerationTargetReader` registry keyed by target type is
# `get_moderation_target_readers`.
def get_event_moderation_target_reader(session: AsyncSession) -> ModerationTargetReader:
    return EventsModerationTargetReader(
        SqlAlchemyEventLifecycleRepository(session),
        event_membership_reader_for(session),
    )


# Owner: chats (epic 19, story 19-10). Reads the chats tables over the given session; membership
# through participations, blocked authors through blocks and staff roles through users.
def get_message_moderation_target_reader(session: AsyncSession) -> ModerationTargetReader:
    chats = SqlAlchemyChatRepository(session)
    messages = SqlAlchemyMessageModerationRepository(session)
    return ChatsMessageModerationTargetReader(
        chats,
        messages,
        SqlAlchemyChatMessageRepository(session),
        ChatsChatMessageReader(chats, messages),
        event_membership_reader_for(session),
        BlocksBlockReader(session),
        UsersAccountReader(session),
    )


# Owner: invitations (epic 16). Replaces the reports `INTERIM (epic 10)` adapter for `invitation`.
def get_invitation_moderation_target_reader(session: AsyncSession) -> ModerationTargetReader:
    return InvitationsModerationTargetReader(SqlAlchemyInvitationRepository(session))


# The reports registry of `ModerationTargetReader`s keyed by target type (story 10-3). users
# serves `user`, `avatar` and `cover_photo`; the others are the readers above. A type without a
# reader raises `ModerationTargetReaderRegistryError`; `validate_moderation_target_readers` runs
# it when the application is created, so the wiring fails at startup.
def _moderation_target_readers(session: AsyncSession) -> tuple[ModerationTargetReader, ...]:
    return (
        UsersModerationTargetReader(SqlAlchemyModerationTargetRepository(session)),
        get_event_moderation_target_reader(session),
        get_message_moderation_target_reader(session),
        get_invitation_moderation_target_reader(session),
    )


def get_moderation_target_readers(
    session: AsyncSession = Depends(get_db),
) -> Mapping[str, ModerationTargetReader]:
    return MappingProxyType(build_moderation_target_registry(_moderation_target_readers(session)))


def validate_moderation_target_readers() -> None:
    # A session is built but never used: the readers open it only when a snapshot is taken.
    build_moderation_target_registry(_moderation_target_readers(AsyncSession()))


def get_invitation_admin_reader(session: AsyncSession = Depends(get_db)) -> InvitationAdminReader:
    return InvitationsInvitationAdminReader(
        SqlAlchemyInvitationRepository(session), SqlAlchemyInvitationCooldownRepository(session)
    )


# Owner: chats (epic 19, story 19-10). Consumer: reports (the moderator view of a reported thread).
def get_chat_message_reader(session: AsyncSession = Depends(get_db)) -> ChatMessageReader:
    return ChatsChatMessageReader(
        SqlAlchemyChatRepository(session), SqlAlchemyMessageModerationRepository(session)
    )


def _build_session_service(
    events: EventRegistry,
    tokens: AccessTokenSigner,
    refresh_tokens: RefreshTokenGenerator,
    access_state: AccessStateStore,
) -> SessionService:
    return AuthSessionService(
        repository_for=SqlAlchemyAuthRepository,
        account_reader_for=UsersAccountReader,
        outbox_for=lambda session: OutboxStore(session, events),
        tokens=tokens,
        refresh_tokens=refresh_tokens,
        access_state=access_state,
        refresh_expire_days=get_settings().refresh_token_expire_days,
    )


# Ports auth provides. `SessionService` writes on the caller's session; the `AccessTokenService`
# implementation validates on the request session and backs the common HTTP dependency
# (`app/core/authentication.py`).
def get_session_service(
    request: Request,
    tokens: AccessTokenSigner = Depends(get_access_token_signer),
    refresh_tokens: RefreshTokenGenerator = Depends(get_refresh_token_generator),
    access_state: AccessStateStore = Depends(get_access_state_store),
) -> SessionService:
    return _build_session_service(
        request.app.state.event_registry, tokens, refresh_tokens, access_state
    )


# Consumer: auth account link (BRQ-01 A12, AC8). Adds the `merge` hold on the caller's session.
def get_account_merge_service(
    request: Request,
    session_service: SessionService = Depends(get_session_service),
    access_state: AccessStateStore = Depends(get_access_state_store),
) -> AccountMergeService:
    events: EventRegistry = request.app.state.event_registry
    return UsersAccountMergeService(
        holds_for=SqlAlchemyAccountHoldRepository,
        outbox_for=lambda session: OutboxStore(session, events),
        sessions=session_service,
        access_state=access_state,
    )


# Consumer: users registration (BRQ-01 S5). Redeems the registration token (Redis GETDEL, Q-E2-1)
# and binds the identity on the caller's session.
def get_registration_token_store(redis: Redis = Depends(get_redis)) -> RegistrationTokenStore:
    """`auth:registration:{token_hash}`; written by the SMS verify use case, redeemed here."""
    return RedisRegistrationTokenStore(redis)


def get_registration_identity_service(
    tokens: RegistrationTokenStore = Depends(get_registration_token_store),
) -> RegistrationIdentityService:
    return AuthRegistrationIdentityService(
        repository_for=SqlAlchemyAuthRepository,
        tokens=tokens,
        token_generator=OpaqueRegistrationTokenGenerator(),
        identifiers=get_identifier_hasher(),
    )


# `auth:staff_activity:{session_id}` (auth.md §2.5): written by staff sign-in, read by the refresh and
# by the staff token validation, which also records every authenticated staff request.
def get_staff_activity_store(redis: Redis = Depends(get_redis)) -> StaffActivityStore:
    return RedisStaffActivityStore(redis)


def get_unknown_email_attempt_store(
    redis: Redis = Depends(get_redis),
) -> UnknownEmailAttemptStore:
    return RedisUnknownEmailAttemptStore(redis)


def get_access_token_service(
    tokens: AccessTokenSigner = Depends(get_access_token_signer),
    repository: AuthRepository = Depends(get_auth_repository),
    account_reader: AccountReader = Depends(get_account_reader),
    access_state: AccessStateStore = Depends(get_access_state_store),
    staff_activity: StaffActivityStore = Depends(get_staff_activity_store),
) -> AuthAccessTokenService:
    return AuthAccessTokenService(
        tokens=tokens,
        repository=repository,
        account_reader=account_reader,
        access_state=access_state,
        staff_activity=staff_activity,
    )


# Phone state and sign-in methods (BRQ-01 R5, R6; BRQ-13 S3, R7); consumers: users, and events
# and participations for PHONE_VERIFICATION_REQUIRED.
def get_identity_reader(session: AsyncSession = Depends(get_db)) -> IdentityReader:
    return AuthIdentityReader(session, get_identifier_hasher())


# Consumers: auth (`consent_required` on sign-in and refresh, BRQ-01 A22, BRQ-14 A3) and
# notifications (C5 marketing gate at send time, BRQ-10 S2, R3, AC7). `has_pending_consents`
# reads the re-consent baselines through `LegalDocumentVersionReader`.
def get_consent_status_reader(
    session: AsyncSession = Depends(get_db),
    legal_documents: LegalDocumentVersionReader = Depends(get_legal_document_version_reader),
) -> ConsentStatusReader:
    return UsersConsentStatusReader(session, legal_documents)


# Consumer: events (publish preconditions PHONE_VERIFICATION_REQUIRED and
# ORGANIZER_ACKNOWLEDGMENT_REQUIRED; BRQ-04 R1, 4.3; BRQ-01 R6, S6).
def get_organizer_eligibility_reader(
    session: AsyncSession = Depends(get_db),
    identities: IdentityReader = Depends(get_identity_reader),
    legal_documents: LegalDocumentVersionReader = Depends(get_legal_document_version_reader),
) -> OrganizerEligibilityReader:
    return UsersOrganizerEligibilityReader(session, identities, legal_documents)


# Consumer: participations (join preconditions, RISK_ACKNOWLEDGMENT_REQUIRED among them, age and
# gender; BRQ-05 4.3, A2, R1; Q-GENDER).
def get_participant_eligibility_reader(
    session: AsyncSession = Depends(get_db),
    identities: IdentityReader = Depends(get_identity_reader),
    legal_documents: LegalDocumentVersionReader = Depends(get_legal_document_version_reader),
) -> ParticipantEligibilityReader:
    return UsersParticipantEligibilityReader(session, identities, legal_documents)


# Counts only (BRQ-13 R14); consumer: analytics (regulator user counter, BRQ-13 S4 steps 1-2).
def get_active_user_count_reader(
    session: AsyncSession = Depends(get_db),
) -> ActiveUserCountReader:
    return AuthActiveUserCountReader(session)


# Staff credentials (BRQ-13 4.3, A12, A16, A17; admin foundation story 13-2). `StaffCredentialService`
# is a writing port on the caller's session (consumer: users staff accounts), `StaffCredentialReader`
# reads per request (consumers: users, notifications staff e-mails), and `PhoneChallengeService`
# keeps its challenge in Redis and sends the SMS (consumer: users data-subject requests).
def get_staff_credential_service(
    request: Request,
    access_state: AccessStateStore = Depends(get_access_state_store),
) -> StaffCredentialService:
    events: EventRegistry = request.app.state.event_registry
    return AuthStaffCredentialService(
        repository_for=SqlAlchemyAuthRepository,
        outbox_for=lambda session: OutboxStore(session, events),
        access_state=access_state,
        setup_tokens=OpaqueSetupTokenGenerator(),
    )


def get_staff_credential_reader(session: AsyncSession = Depends(get_db)) -> StaffCredentialReader:
    return AuthStaffCredentialReader(SqlAlchemyAuthRepository(session))


def get_sms_provider() -> SmsProvider:
    return build_sms_provider(get_settings().sms_provider)


def get_phone_challenge_store(redis: Redis = Depends(get_redis)) -> PhoneChallengeStore:
    return RedisPhoneChallengeStore(redis)


def get_phone_challenge_service(
    store: PhoneChallengeStore = Depends(get_phone_challenge_store),
    sms_provider: SmsProvider = Depends(get_sms_provider),
) -> PhoneChallengeService:
    settings = get_settings()
    return AuthPhoneChallengeService(
        repository_for=SqlAlchemyAuthRepository,
        account_reader_for=UsersAccountReader,
        store=store,
        code_hasher=HmacOtpCodeHasher(settings.auth_otp_hmac_key),
        sms_provider=sms_provider,
        code_generator=generate_otp_code,
        dev_otp_code=settings.dev_otp_code,
    )


# Staff sign-in (BRQ-13 A16, R11; admin foundation story 13-3). The staff access token lives 5
# minutes (D-10); the bcrypt hasher keeps a dummy hash made once per process and the common-password
# list is read once, so both are process-wide.
def get_staff_access_token_signer() -> AccessTokenSigner:
    settings = get_settings()
    return JwtAccessTokenSigner(
        secret=settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
        access_expire_minutes=STAFF_ACCESS_TOKEN_MINUTES,
    )


@cache
def get_staff_password_hasher() -> StaffPasswordHasher:
    return BcryptStaffPasswordHasher()


@cache
def get_common_password_provider() -> CommonPasswordProvider:
    return FileCommonPasswordProvider(read_common_passwords())


# Outbox composition (AD-4). A module declares the events it emits as `EventDefinition`s and its
# reactions as `Subscriber`s; both are listed here and nowhere else. The API and the worker
# build the registries at startup, and a defect in them stops the process.
# `legal_documents` emits `document.took_effect` v1, declared in
# `app/common/contracts/legal_documents.py` next to its port. `reports` and `events` declare the
# events they emit in their own modules (one of its 14 is reserved and never emitted).
# `events` consumes `participations`, `media` and `places` events declared as placeholders in
# `app/common/contracts/<owner>_events.py` until the owner's epic takes them over (events story 2).
MODULE_EVENTS: Mapping[str, tuple[EventDefinition, ...]] = {
    "auth": AUTH_EVENTS,
    "audits": AUDITS_EVENTS,
    "users": USERS_EVENTS,
    "legal_documents": LEGAL_DOCUMENTS_EVENTS,
    "reports": REPORTS_EVENTS,
    "events": EVENTS_EVENTS,
    "participations": PARTICIPATIONS_EVENTS,
    "media": MEDIA_EVENTS,
    "blocks": BLOCKS_EVENTS,
    "invitations": INVITATIONS_EVENTS,
    "attendances": ATTENDANCES_EVENTS,
    "places": PLACES_EVENTS,
    "chats": CHATS_EVENTS,
    "plans": PLANS_EVENTS,
    "incidents": INCIDENTS_EVENTS,
}


def build_subscribers() -> tuple[Subscriber, ...]:
    """The modules' subscribers, built with their repositories and, for a subscriber that
    emits, the outbox."""
    events = build_event_registry()
    access_state = get_worker_access_state_store()
    sessions = get_worker_session_service(events, access_state)

    def outbox_for(session: AsyncSession) -> EventOutbox:
        return OutboxStore(session, events)

    audit = build_audit_service(events)

    return (
        reload_stop_words_subscriber(SqlAlchemyStopWordRepository, _STOP_WORD_CACHE),
        reattribute_merged_cases_subscriber(SqlAlchemyMergeRepository),
        *event_review_subscribers(
            reviews_for=SqlAlchemyEventReviewRepository,
            closing_for=SqlAlchemyCaseClosingRepository,
            cases_for=SqlAlchemyReportCaseRepository,
            numbers_for=SqlAlchemyCaseNumberRepository,
            decisions_for=SqlAlchemyAutomatedDecisionRepository,
            outbox_for=outbox_for,
            media=get_worker_media_attachment_service(),
        ),
        erase_deleted_user_subscriber(SqlAlchemyAuthRepository),
        reset_marketing_consents_subscriber(SqlAlchemyConsentRepository, outbox_for),
        apply_moderation_hold_subscriber(
            holds_for=SqlAlchemyAccountHoldRepository,
            accounts_for=UsersAccountReader,
            identities_for=get_worker_identity_reader,
            flags_for=SqlAlchemyIdentityFlagRepository,
            outbox_for=outbox_for,
            sessions=sessions,
            access_state=access_state,
        ),
        release_reverted_hold_subscriber(
            holds_for=SqlAlchemyAccountHoldRepository,
            accounts_for=UsersAccountReader,
            outbox_for=outbox_for,
            sessions=sessions,
            access_state=access_state,
        ),
        release_ended_hold_subscriber(
            holds_for=SqlAlchemyAccountHoldRepository,
            accounts_for=UsersAccountReader,
            outbox_for=outbox_for,
            sessions=sessions,
            access_state=access_state,
        ),
        hide_on_moderation_subscriber(SqlAlchemyMediaObjectRepository, outbox_for),
        apply_moderation_action_subscriber(
            SqlAlchemyEventLifecycleRepository, get_participation_terms_service(), outbox_for
        ),
        revert_moderation_action_subscriber(
            SqlAlchemyEventLifecycleRepository, get_participation_terms_service(), outbox_for
        ),
        apply_owner_status_subscriber(
            SqlAlchemyEventLifecycleRepository, get_participation_terms_service(), outbox_for
        ),
        cancel_events_of_deleted_user_subscriber(
            SqlAlchemyEventLifecycleRepository, get_participation_terms_service(), outbox_for
        ),
        count_leave_after_change_subscriber(SqlAlchemyEventLifecycleRepository),
        apply_media_rejected_subscriber(SqlAlchemyEventLifecycleRepository, outbox_for),
        apply_media_hidden_subscriber(SqlAlchemyEventLifecycleRepository, outbox_for),
        recheck_place_hours_subscriber(
            SqlAlchemyEventLifecycleRepository, PlacesPlaceCatalogReader, outbox_for
        ),
        restore_on_revert_subscriber(SqlAlchemyMediaObjectRepository, outbox_for),
        remove_on_finalize_subscriber(SqlAlchemyMediaObjectRepository),
        release_case_media_subscriber(SqlAlchemyMediaAttachmentRepository),
        erase_user_media_subscriber(
            SqlAlchemyMediaObjectRepository,
            SqlAlchemyMediaAttachmentRepository,
            get_worker_media_file_source(),
        ),
        purge_released_hold_subscriber(
            SqlAlchemyMediaObjectRepository,
            SqlAlchemyMediaAttachmentRepository,
            get_worker_media_file_source(),
        ),
        *delete_on_age_check_subscribers(
            holds_for=SqlAlchemyAccountHoldRepository,
            deletions_for=SqlAlchemyAccountDeletionRepository,
            consents_for=SqlAlchemyConsentRepository,
            accounts_for=UsersAccountReader,
            working_days_for=get_working_day_calendar_reader,
            outbox_for=outbox_for,
            sessions=sessions,
            access_state=access_state,
        ),
        record_staff_sign_in_subscriber(audit, UsersAccountReader),
        record_staff_lockout_subscriber(audit),
        record_system_moderation_action_subscriber(audit),
        accept_on_join_subscriber(SqlAlchemyInvitationRepository),
        mark_reported_subscriber(SqlAlchemyInvitationRepository),
        *join_request_subscribers(
            SqlAlchemyRequestProjectionRepository, UsersAccountReader, event_reader_for
        ),
        *erasure_and_block_subscribers(
            SqlAlchemyInvitationRepository, SqlAlchemyPrivateLinkRepository
        ),
        *export_subscribers(SqlAlchemyRequestProjectionRepository, UsersAccountReader),
        *reports_subscribers(
            SqlAlchemyRequestProjectionRepository, UsersAccountReader, event_reader_for
        ),
        *lifecycle_subscribers(SqlAlchemyRequestProjectionRepository),
        request_expiry_on_published_subscriber(outbox_for),
        request_expiry_on_changed_subscriber(outbox_for),
        expire_on_cancelled_subscriber(SqlAlchemyPrivateLinkRepository),
        *event_terms_subscribers(SqlAlchemyParticipationRepository, outbox_for),
        *account_and_block_subscribers(SqlAlchemyParticipationRepository, outbox_for),
        *reliability_subscribers(SqlAlchemyReliabilityRepository, outbox_for),
        *restriction_projection_subscribers(SqlAlchemyReliabilityRepository, outbox_for),
        *cooldown_projection_subscribers(SqlAlchemyInvitationCooldownRepository, outbox_for),
        remove_user_blocks_subscriber(SqlAlchemyBlockRepository, outbox_for),
        move_merged_blocks_subscriber(SqlAlchemyBlockRepository),
        *build_notification_subscribers(build_notification_deps(events)),
        *chat_lifecycle_subscribers(
            SqlAlchemyChatRepository,
            event_reader_for,
            outbox_for,
            state_frames_for(
                SqlAlchemyChatRepository,
                event_membership_reader_for,
                BlocksBlockReader,
                lambda: RedisChatRealtimeStore(get_worker_redis()),
            ),
        ),
        *message_moderation_subscribers(
            ModerationDeps(
                chats_for=SqlAlchemyChatRepository,
                messages_for=SqlAlchemyMessageModerationRepository,
                memberships_for=event_membership_reader_for,
                blocks_for=BlocksBlockReader,
                outbox_for=outbox_for,
                realtime_for=lambda: RedisChatRealtimeStore(get_worker_redis()),
            )
        ),
        *event_lifecycle_subscribers(
            SqlAlchemyAttendanceEventStateRepository, event_reader_for, outbox_for
        ),
        *build_plans_subscribers(build_plans_deps(events)),
        *attend_subscribers(SqlAlchemyDailyCounterRepository, event_reader_for),
        *metrics_subscribers(
            SqlAlchemyEventMetricRepository, SqlAlchemyWeeklyMetricRepository, event_reader_for
        ),
        *erasure_subscribers(SqlAlchemyChatRepository),
        *realtime_reaction_subscribers(
            RealtimeReactionDeps(
                chats_for=SqlAlchemyChatRepository,
                memberships_for=event_membership_reader_for,
                blocks_for=BlocksBlockReader,
                realtime_for=lambda: RedisChatRealtimeStore(get_worker_redis()),
                registry_for=lambda: RedisChatRealtimeStore(get_worker_redis()),
            )
        ),
    )


# The worker has no request: a job or subscriber that changes an account status gets its
# `AccessStateStore` over the worker's own Redis client (`app/core/redis.py`) and a
# `SessionService` composed like `get_session_service`. Both write on the session they are
# given; the store connects on first use.
def get_worker_access_state_store() -> AccessStateStore:
    return WorkerAccessStateStore()


def get_worker_session_service(
    events: EventRegistry, access_state: AccessStateStore
) -> SessionService:
    return _build_session_service(
        events, get_access_token_signer(), get_refresh_token_generator(), access_state
    )


# Personal data export (BRQ-02 S6; `_ports.md` `PersonalDataExportProvider`). Every module that
# keeps personal data adds its name to `EXPECTED_EXPORT_MODULES` and its provider to
# `get_export_providers` in its own epic (events, participations, attendances, chats, reports);
# the API and the worker refuse to start while an expected module has no provider. The users
# section is written by users itself, so no provider may be named `users`.
EXPECTED_EXPORT_MODULES: frozenset[str] = frozenset(
    {"events", "participations", "attendances", "reports", "chats"}
)
USERS_EXPORT_SECTION = "users"


class ExportProviderRegistryError(RuntimeError):
    """The export providers do not match the modules that must provide one."""


def get_export_providers() -> tuple[PersonalDataExportProvider, ...]:
    return (
        EventsPersonalDataExportService(_own_session, SqlAlchemyEventRepository),
        ParticipationsPersonalDataExportReader(_own_session),
        AttendancesPersonalDataExportReader(_own_session),
        ReportsPersonalDataExportReader(_own_session),
        ChatsPersonalDataExportReader(_own_session),
    )


def build_export_providers(
    providers: Iterable[PersonalDataExportProvider] | None = None,
    expected_modules: Iterable[str] | None = None,
) -> Mapping[str, PersonalDataExportProvider]:
    """The providers keyed by `module`. Raises `ExportProviderRegistryError` on a module bound
    twice, a provider named `users`, and an expected module without a provider."""
    bound: dict[str, PersonalDataExportProvider] = {}
    for provider in get_export_providers() if providers is None else providers:
        if provider.module == USERS_EXPORT_SECTION:
            raise ExportProviderRegistryError(
                "the users section of a data export is written by users itself"
            )
        if provider.module in bound:
            raise ExportProviderRegistryError(
                f"module {provider.module} has more than one personal data export provider"
            )
        bound[provider.module] = provider
    expected = EXPECTED_EXPORT_MODULES if expected_modules is None else frozenset(expected_modules)
    missing = sorted(expected - bound.keys())
    if missing:
        raise ExportProviderRegistryError(
            "no personal data export provider is bound for: " + ", ".join(missing)
        )
    return MappingProxyType(bound)


# The worker has no `app.state`: a job that writes or deletes export files opens one client from
# the settings for its run.
def get_worker_media_file_source() -> MediaFileStorageSource:
    return S3MediaFileSource(WorkerObjectStorage())


def get_worker_object_storage() -> DataExportStorageSource:
    return WorkerObjectStorage()


class _WorkerImageUrlSigner:
    """Jobs retain and release images; they never hand a URL to a client."""

    async def sign_get(self, object_key: str, *, ttl_seconds: int) -> str:
        raise RuntimeError("a job does not sign image URLs")


# The worker has no `app.state` storage client: its `MediaAttachmentService` serves `retain` and
# `release` only (reports closing and purge jobs).
def get_worker_media_attachment_service() -> MediaAttachmentService:
    return MediaAttachmentServiceImpl(
        repository_for=SqlAlchemyMediaAttachmentRepository,
        signer=_WorkerImageUrlSigner(),
        cdn_base_url=get_settings().media_cdn_base_url,
    )


class _WorkerPresignImageUrlSigner:
    """Signs a cover URL from a worker run with its own short-lived storage client."""

    async def sign_get(self, object_key: str, *, ttl_seconds: int) -> str:
        async with WorkerObjectStorage().open() as storage:
            return await S3ImageUrlSigner(storage).sign_get(object_key, ttl_seconds=ttl_seconds)


# `EventReader` over a job's or subscriber's session (notifications). Composed like
# `get_event_reader` without the request.
def get_worker_event_reader(session: AsyncSession) -> EventReader:
    return EventsEventReader(
        SqlAlchemyEventRepository(session),
        event_membership_reader_for(session),
        MediaImageReader(
            SqlAlchemyMediaObjectRepository(session),
            _WorkerPresignImageUrlSigner(),
            get_settings().media_cdn_base_url,
        ),
        PlacesPlaceCatalogReader(session),
    )


def get_worker_identity_reader(session: AsyncSession) -> IdentityReader:
    return AuthIdentityReader(session, get_identifier_hasher())


# Owner: plans (epic 18). The repositories and readers its subscribers and jobs use, built once
# per process; each is a factory over the session of the delivery or the job run. A later plans
# story appends its own factory (the reminder repository) to `PlansDeps` and here.
def build_plans_deps(events: EventRegistry) -> PlansDeps:
    return PlansDeps(
        items_for=SqlAlchemyPlanItemRepository,
        accounts_for=UsersAccountReader,
        events_for=event_reader_for,
        memberships_for=event_membership_reader_for,
        outbox_for=lambda session: OutboxStore(session, events),
        clock=utc_now,
        reminders_for=SqlAlchemyPlanReminderRepository,
    )


# Owner: notifications (epic 20). The readers and providers its subscribers and jobs use, built
# once per process; each reader is a factory over the session of the delivery or the job run.
# `EventReader`, `EventMembershipReader` and `StaffCredentialReader` are the real readers;
# `AttendanceRecordReader` is the attendances reader over the session of the delivery or job.
def build_notification_deps(events: EventRegistry) -> NotificationDeps:
    return NotificationDeps(
        accounts_for=UsersAccountReader,
        consents_for=lambda session: UsersConsentStatusReader(
            session, get_legal_document_version_reader(session)
        ),
        events_for=get_worker_event_reader,
        memberships_for=event_membership_reader_for,
        attendance_for=AttendancesAttendanceRecordReader,
        blocks_for=BlocksBlockReader,
        identities_for=get_worker_identity_reader,
        staff_credentials_for=lambda session: AuthStaffCredentialReader(
            SqlAlchemyAuthRepository(session)
        ),
        outbox_for=lambda session: OutboxStore(session, events),
        push=get_push_provider(),
        sms=get_sms_provider(),
        email=get_email_provider(),
        clock=utc_now,
        push_token_cipher=get_push_token_cipher(),
        notifications_for=SqlAlchemyNotificationRepository,
        deliveries_for=SqlAlchemyDeliveryRepository,
        push_tokens_for=SqlAlchemyPushTokenRepository,
        settings_for=SqlAlchemySettingRepository,
        staff_alerts_for=SqlAlchemyStaffAlertRepository,
        staff_push_tokens_for=SqlAlchemyStaffPushTokenRepository,
        check_off_schedules_for=SqlAlchemyCheckOffScheduleRepository,
    )


def build_module_jobs() -> tuple[JobDefinition, ...]:
    """The modules' jobs, built with their repositories; `app/worker.py` registers them."""
    events = build_event_registry()
    access_state = get_worker_access_state_store()
    export_storage = get_worker_object_storage()
    return (
        purge_activity_days_job(SqlAlchemyAuthRepository),
        expire_links_at_start_job(
            links_for=SqlAlchemyPrivateLinkRepository, events_for=event_reader_for
        ),
        purge_expired_sessions_job(SqlAlchemyAuthRepository),
        purge_completed_job(SqlAlchemyRequestProjectionRepository),
        activate_due_versions_job(
            repository_for=SqlAlchemyLegalDocumentActivationRepository,
            outbox_for=lambda session: OutboxStore(session, events),
            unit_of_work_for=SqlAlchemyUnitOfWork,
        ),
        expire_staff_setup_tokens_job(SqlAlchemyAuthRepository),
        expire_identity_flags_job(SqlAlchemyIdentityFlagRepository),
        process_account_deletions_job(
            holds_for=SqlAlchemyAccountHoldRepository,
            deletions_for=SqlAlchemyAccountDeletionRepository,
            exports_for=SqlAlchemyDataExportRepository,
            outbox_for=lambda session: OutboxStore(session, events),
            unit_of_work_for=SqlAlchemyUnitOfWork,
            storage=export_storage,
            delete_idempotency_keys=delete_for_principal,
            open_matters=get_worker_open_matters_reader(),
            working_days_for=get_working_day_calendar_reader,
            sessions=get_worker_session_service(events, access_state),
            access_state=access_state,
            alerts=get_staff_alert_service(),
        ),
        release_held_scopes_job(
            deletions_for=SqlAlchemyAccountDeletionRepository,
            outbox_for=lambda session: OutboxStore(session, events),
            unit_of_work_for=SqlAlchemyUnitOfWork,
            open_matters=get_worker_open_matters_reader(),
        ),
        build_data_export_job(
            exports_for=SqlAlchemyDataExportRepository,
            consents_for=SqlAlchemyConsentRepository,
            identities_for=get_worker_identity_reader,
            outbox_for=lambda session: OutboxStore(session, events),
            providers=build_export_providers(),
            storage=export_storage,
        ),
        purge_abandoned_uploads_job(
            purge_for=SqlAlchemyMediaPurgeRepository,
            media_for=SqlAlchemyMediaObjectRepository,
            storage=get_worker_media_file_source(),
        ),
        purge_orphans_job(
            purge_for=SqlAlchemyMediaPurgeRepository,
            media_for=SqlAlchemyMediaObjectRepository,
            storage=get_worker_media_file_source(),
        ),
        purge_removed_job(
            purge_for=SqlAlchemyMediaPurgeRepository,
            media_for=SqlAlchemyMediaObjectRepository,
            storage=get_worker_media_file_source(),
        ),
        restrict_file_job(
            media_for=SqlAlchemyMediaObjectRepository,
            unit_of_work_for=SqlAlchemyUnitOfWork,
            storage=get_worker_media_file_source(),
            purger=LoggingCdnPurger(),
            public_prefix=get_settings().media_public_prefix,
            restricted_prefix=get_settings().media_restricted_prefix,
        ),
        expire_data_exports_job(
            exports_for=SqlAlchemyDataExportRepository,
            outbox_for=lambda session: OutboxStore(session, events),
            unit_of_work_for=SqlAlchemyUnitOfWork,
            storage=export_storage,
        ),
        close_answered_cases_job(
            cases_for=SqlAlchemyCaseClosingRepository,
            outbox_for=lambda session: OutboxStore(session, events),
            media=get_worker_media_attachment_service(),
        ),
        dispatch_moderation_actions_job(
            actions_for=SqlAlchemyModerationActionRepository,
            outbox_for=lambda session: OutboxStore(session, events),
        ),
        flag_case_deadlines_job(
            deadlines_for=SqlAlchemyDeadlineRepository, alerts=get_staff_alert_service()
        ),
        purge_retained_cases_job(
            retention_for=SqlAlchemyRetentionRepository,
            outbox_for=lambda session: OutboxStore(session, events),
        ),
        finalize_photo_decisions_job(
            actions_for=SqlAlchemyModerationActionRepository,
            outbox_for=lambda session: OutboxStore(session, events),
        ),
        expire_automated_decisions_job(
            decisions_for=SqlAlchemyAutomatedDecisionRepository,
            cases_for=SqlAlchemyCaseClosingRepository,
            outbox_for=lambda session: OutboxStore(session, events),
            media=get_worker_media_attachment_service(),
        ),
        purge_access_log_job(SqlAlchemyAuditAccessRepository),
        verify_chain_job(SqlAlchemyAuditChainRepository, get_staff_alert_service()),
        auto_approve_overdue_reviews_job(
            events_for=SqlAlchemyEventLifecycleRepository,
            terms=get_participation_terms_service(),
            outbox_for=lambda session: OutboxStore(session, events),
        ),
        emit_started_job(
            events_for=SqlAlchemyEventLifecycleRepository,
            outbox_for=lambda session: OutboxStore(session, events),
        ),
        complete_finished_job(
            events_for=SqlAlchemyEventLifecycleRepository,
            terms=get_participation_terms_service(),
            outbox_for=lambda session: OutboxStore(session, events),
        ),
        promote_waitlist_job(
            participations_for=SqlAlchemyParticipationRepository,
            outbox_for=lambda session: OutboxStore(session, events),
        ),
        process_event_start_job(
            participations_for=SqlAlchemyParticipationRepository,
            events_for=event_reader_for,
            outbox_for=lambda session: OutboxStore(session, events),
        ),
        sweep_event_starts_job(
            participations_for=SqlAlchemyParticipationRepository,
            events_for=event_reader_for,
            outbox_for=lambda session: OutboxStore(session, events),
        ),
        recalculate_reliability_job(
            reliability_for=SqlAlchemyReliabilityRepository,
            decisions=get_automated_decision_service(),
        ),
        *build_notification_jobs(build_notification_deps(events)),
        create_author_record_job(
            states_for=SqlAlchemyAttendanceEventStateRepository,
            records_for=SqlAlchemyAttendanceRecordRepository,
            events_for=event_reader_for,
            outbox_for=lambda session: OutboxStore(session, events),
        ),
        evaluate_recording_job(
            states_for=SqlAlchemyAttendanceEventStateRepository,
            records_for=SqlAlchemyAttendanceRecordRepository,
            events_for=event_reader_for,
            memberships_for=event_membership_reader_for,
            outbox_for=lambda session: OutboxStore(session, events),
        ),
        sweep_job(
            states_for=SqlAlchemyAttendanceEventStateRepository,
            records_for=SqlAlchemyAttendanceRecordRepository,
            events_for=event_reader_for,
            memberships_for=event_membership_reader_for,
            outbox_for=lambda session: OutboxStore(session, events),
        ),
        close_chats_job(
            chats_for=SqlAlchemyChatRepository,
            memberships_for=event_membership_reader_for,
            outbox_for=lambda session: OutboxStore(session, events),
            realtime_for=lambda: RedisChatRealtimeStore(get_worker_redis()),
        ),
        *build_plans_jobs(build_plans_deps(events)),
        count_kz_users_job(
            counts_for=SqlAlchemyKzCountRepository,
            readers_for=AuthActiveUserCountReader,
            unit_of_work_for=SqlAlchemyUnitOfWork,
            alerts=get_staff_alert_service(),
        ),
        recalculate_metrics_job(
            readers_for=AttendancesAttendanceMetricsReader,
            event_metrics_for=SqlAlchemyEventMetricRepository,
            weekly_metrics_for=SqlAlchemyWeeklyMetricRepository,
            state_for=SqlAlchemyMetricsStateRepository,
            events_for=event_reader_for,
            unit_of_work_for=SqlAlchemyUnitOfWork,
        ),
        flag_deadlines_job(
            deadlines_for=SqlAlchemyIncidentDeadlineRepository, alerts=get_staff_alert_service()
        ),
        erase_notice_recipients_job(notices_for=SqlAlchemyNoticeRecipientRepository),
    )


def build_event_registry(
    module_events: Mapping[str, Iterable[EventDefinition]] | None = None,
) -> EventRegistry:
    return EventRegistry.build(MODULE_EVENTS if module_events is None else module_events)


def build_subscriber_registry(
    events: EventRegistry,
    subscribers: Iterable[Subscriber] | None = None,
) -> SubscriberRegistry:
    return SubscriberRegistry.build(
        build_subscribers() if subscribers is None else subscribers,
        events,
    )


def get_event_outbox(request: Request, session: AsyncSession = Depends(get_db)) -> EventOutbox:
    return OutboxStore(session, request.app.state.event_registry)


# Vendor ports (CAP-13). `*_PROVIDER` settings were checked at startup; modules depend on the
# Protocols in `app/common/integrations` and receive the selected implementation here.
def get_push_provider() -> PushProvider:
    settings = get_settings()
    return build_push_provider(
        settings.push_provider,
        fcm_credentials_file=settings.fcm_credentials_file,
        fcm_project_id=settings.fcm_project_id,
        fcm_http_timeout_seconds=settings.fcm_http_timeout_seconds,
    )


def get_email_provider() -> EmailProvider:
    return build_email_provider(get_settings().email_provider)


def get_geocoding_provider() -> GeocodingProvider:
    settings = get_settings()
    return build_geocoding_provider(
        settings.geocoding_provider,
        maptiler_api_key=settings.maptiler_api_key,
        maptiler_base_url=settings.maptiler_base_url,
    )


def get_admin_audit_context(
    request: Request,
    audit: AuditService = Depends(get_audit_service),
    credentials: StaffCredentialReader = Depends(get_staff_credential_reader),
) -> AdminAuditContext:
    return AdminAuditContext(
        service=audit,
        session_maker=request.app.state.session_maker,
        credentials=credentials,
    )


def get_setup_link_builder() -> SetupLinkBuilder:
    return SetupLinkBuilder(get_settings().admin_app_base_url)


# Owner: notifications (story 20-4). The AES-GCM cipher of the stored push tokens, keyed by
# NOTIFICATIONS_TOKEN_KEY (Decision Q-NOTIFICATIONS-6, D-6); one per process.
@cache
def get_push_token_cipher() -> PushTokenCipher:
    return AesGcmPushTokenCipher(get_settings().notifications_token_keys)
