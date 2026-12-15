from collections.abc import Callable, Mapping
from typing import Annotated

from fastapi import Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.invitation_files import InvitationAdminReader
from app.common.contracts.media import MediaAttachmentService, MediaReader
from app.common.contracts.moderation_targets import ModerationTargetReader
from app.common.contracts.people import PersonReader
from app.common.contracts.staff_credentials import StaffCredentialReader
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.events.outbox import EventOutbox
from app.common.pagination.schemas import BaseListRequest, SortingMethod, build_base_list_request
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_account_reader,
    get_admin_audit_context,
    get_event_outbox,
    get_event_reader,
    get_invitation_admin_reader,
    get_media_attachment_service,
    get_media_reader,
    get_moderation_target_readers,
    get_person_reader,
    get_staff_credential_reader,
    get_stop_word_cache,
    get_working_day_calendar_reader,
)
from app.modules.reports.application.use_cases.archive_admin_stop_word import (
    ArchiveAdminStopWordUseCase,
)
from app.modules.reports.application.use_cases.assign_admin_case import AssignAdminCaseUseCase
from app.modules.reports.application.use_cases.create_admin_action import (
    CreateAdminActionUseCase,
)
from app.modules.reports.application.use_cases.create_admin_stop_word import (
    CreateAdminStopWordUseCase,
)
from app.modules.reports.application.use_cases.create_appeal import CreateAppealUseCase
from app.modules.reports.application.use_cases.create_guest_complaint import (
    CreateGuestComplaintUseCase,
)
from app.modules.reports.application.use_cases.create_invitation_spam_report import (
    CreateInvitationSpamReportUseCase,
)
from app.modules.reports.application.use_cases.create_report import CreateReportUseCase
from app.modules.reports.application.use_cases.decide_admin_appeal import (
    DecideAdminAppealUseCase,
)
from app.modules.reports.application.use_cases.get_admin_action import GetAdminActionUseCase
from app.modules.reports.application.use_cases.get_admin_case import GetAdminCaseUseCase
from app.modules.reports.application.use_cases.get_automated_decision import (
    GetAutomatedDecisionUseCase,
)
from app.modules.reports.application.use_cases.get_invitation_file import GetInvitationFileUseCase
from app.modules.reports.application.use_cases.get_report_case import GetReportCaseUseCase
from app.modules.reports.application.use_cases.get_report_decision import (
    GetReportDecisionUseCase,
)
from app.modules.reports.application.use_cases.list_admin_actions import ListAdminActionsUseCase
from app.modules.reports.application.use_cases.list_admin_automated_decisions import (
    ListAdminAutomatedDecisionsUseCase,
)
from app.modules.reports.application.use_cases.list_admin_cases import ListAdminCasesUseCase
from app.modules.reports.application.use_cases.list_admin_queue import ListAdminQueueUseCase
from app.modules.reports.application.use_cases.list_admin_reply_templates import (
    ListAdminReplyTemplatesUseCase,
)
from app.modules.reports.application.use_cases.list_admin_stop_words import (
    ListAdminStopWordsUseCase,
)
from app.modules.reports.application.use_cases.list_assignable_staff import (
    ListAssignableStaffUseCase,
)
from app.modules.reports.application.use_cases.list_report_categories import (
    ListReportCategoriesUseCase,
)
from app.modules.reports.application.use_cases.record_police_report import (
    RecordPoliceReportUseCase,
)
from app.modules.reports.application.use_cases.register_admin_case import (
    RegisterAdminCaseUseCase,
)
from app.modules.reports.application.use_cases.reply_to_admin_case import (
    ReplyToAdminCaseUseCase,
)
from app.modules.reports.application.use_cases.resolve_age_check import ResolveAgeCheckUseCase
from app.modules.reports.application.use_cases.resolve_invitation_file import (
    ResolveInvitationFileUseCase,
)
from app.modules.reports.application.use_cases.triage_admin_case import TriageAdminCaseUseCase
from app.modules.reports.application.use_cases.update_admin_stop_word import (
    UpdateAdminStopWordUseCase,
)
from app.modules.reports.domain.interfaces.stores import StopWordCache
from app.modules.reports.infrastructure.persistence.sqlalchemy_admin_action_repository import (
    SqlAlchemyAdminActionRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_admin_case_repository import (
    SqlAlchemyAdminCaseRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_admin_queue_repository import (
    SqlAlchemyAdminQueueRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_appeal_repository import (
    SqlAlchemyAppealRepository,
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
from app.modules.reports.infrastructure.persistence.sqlalchemy_case_view_repository import (
    SqlAlchemyCaseViewRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_decision_repository import (
    SqlAlchemyDecisionRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_invitation_file_repository import (
    SqlAlchemyInvitationFileRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_moderation_action_repository import (
    SqlAlchemyModerationActionRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_reply_template_repository import (
    SqlAlchemyReplyTemplateRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_report_case_repository import (
    SqlAlchemyReportCaseRepository,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_stop_word_repository import (
    SqlAlchemyStopWordRepository,
)


def report_list_params(default_sort_key: str) -> Callable[..., BaseListRequest]:
    """The shared list parameters with the reports defaults: `default_sort_key`, ascending."""

    def get_params(
        page_number: Annotated[int, Query(ge=1)] = 1,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        sorting_method: Annotated[SortingMethod, Query()] = SortingMethod.ASC,
        sort_key: Annotated[
            str,
            Query(
                min_length=1,
                description="Column to sort by. Invalid -> INVALID_SORT_KEY (422).",
            ),
        ] = default_sort_key,
    ) -> BaseListRequest:
        return build_base_list_request(
            page_number=page_number,
            limit=limit,
            sorting_method=sorting_method,
            sort_key=sort_key,
        )

    return get_params


ReportCategoryListDep = Annotated[BaseListRequest, Depends(report_list_params("position"))]


def list_report_categories_use_case() -> ListReportCategoriesUseCase:
    return ListReportCategoriesUseCase()


ListReportCategoriesUseCaseDep = Annotated[
    ListReportCategoriesUseCase, Depends(list_report_categories_use_case)
]


def create_report_use_case(
    session: AsyncSession = Depends(get_db),
    target_readers: Mapping[str, ModerationTargetReader] = Depends(get_moderation_target_readers),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> CreateReportUseCase:
    return CreateReportUseCase(
        SqlAlchemyReportCaseRepository(session),
        SqlAlchemyCaseNumberRepository(session),
        SqlAlchemyModerationActionRepository(session),
        target_readers,
        media,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


CreateReportUseCaseDep = Annotated[CreateReportUseCase, Depends(create_report_use_case)]


def get_report_case_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    media: MediaReader = Depends(get_media_reader),
) -> GetReportCaseUseCase:
    return GetReportCaseUseCase(SqlAlchemyCaseViewRepository(session), people, media)


GetReportCaseUseCaseDep = Annotated[GetReportCaseUseCase, Depends(get_report_case_use_case)]


def get_report_decision_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
) -> GetReportDecisionUseCase:
    return GetReportDecisionUseCase(SqlAlchemyDecisionRepository(session), people)


GetReportDecisionUseCaseDep = Annotated[
    GetReportDecisionUseCase, Depends(get_report_decision_use_case)
]


def get_automated_decision_use_case(
    session: AsyncSession = Depends(get_db),
) -> GetAutomatedDecisionUseCase:
    return GetAutomatedDecisionUseCase(SqlAlchemyAutomatedDecisionRepository(session))


GetAutomatedDecisionUseCaseDep = Annotated[
    GetAutomatedDecisionUseCase, Depends(get_automated_decision_use_case)
]


def create_invitation_spam_report_use_case(
    session: AsyncSession = Depends(get_db),
    target_readers: Mapping[str, ModerationTargetReader] = Depends(get_moderation_target_readers),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> CreateInvitationSpamReportUseCase:
    return CreateInvitationSpamReportUseCase(
        SqlAlchemyReportCaseRepository(session),
        SqlAlchemyCaseNumberRepository(session),
        SqlAlchemyAutomatedDecisionRepository(session),
        target_readers,
        media,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


CreateInvitationSpamReportUseCaseDep = Annotated[
    CreateInvitationSpamReportUseCase, Depends(create_invitation_spam_report_use_case)
]


def create_guest_complaint_use_case(
    session: AsyncSession = Depends(get_db),
    target_readers: Mapping[str, ModerationTargetReader] = Depends(get_moderation_target_readers),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> CreateGuestComplaintUseCase:
    return CreateGuestComplaintUseCase(
        SqlAlchemyReportCaseRepository(session),
        SqlAlchemyCaseNumberRepository(session),
        target_readers,
        media,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


CreateGuestComplaintUseCaseDep = Annotated[
    CreateGuestComplaintUseCase, Depends(create_guest_complaint_use_case)
]


def create_appeal_use_case(
    session: AsyncSession = Depends(get_db),
    working_days: WorkingDayCalendarReader = Depends(get_working_day_calendar_reader),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> CreateAppealUseCase:
    return CreateAppealUseCase(
        SqlAlchemyReportCaseRepository(session),
        SqlAlchemyCaseNumberRepository(session),
        SqlAlchemyAppealRepository(session),
        working_days,
        media,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


CreateAppealUseCaseDep = Annotated[CreateAppealUseCase, Depends(create_appeal_use_case)]


def list_admin_queue_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
) -> ListAdminQueueUseCase:
    return ListAdminQueueUseCase(SqlAlchemyAdminQueueRepository(session), people, accounts)


ListAdminQueueUseCaseDep = Annotated[ListAdminQueueUseCase, Depends(list_admin_queue_use_case)]


def list_admin_cases_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
) -> ListAdminCasesUseCase:
    return ListAdminCasesUseCase(SqlAlchemyAdminQueueRepository(session), people)


ListAdminCasesUseCaseDep = Annotated[ListAdminCasesUseCase, Depends(list_admin_cases_use_case)]


def list_admin_reply_templates_use_case(
    session: AsyncSession = Depends(get_db),
) -> ListAdminReplyTemplatesUseCase:
    return ListAdminReplyTemplatesUseCase(SqlAlchemyReplyTemplateRepository(session))


ListAdminReplyTemplatesUseCaseDep = Annotated[
    ListAdminReplyTemplatesUseCase, Depends(list_admin_reply_templates_use_case)
]


def _admin_case_parts(
    session: AsyncSession,
) -> tuple[SqlAlchemyAdminCaseRepository, SqlAlchemyAdminActionRepository]:
    return SqlAlchemyAdminCaseRepository(session), SqlAlchemyAdminActionRepository(session)


def get_admin_case_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    media: MediaReader = Depends(get_media_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> GetAdminCaseUseCase:
    return GetAdminCaseUseCase(*_admin_case_parts(session), people, accounts, media, audit)


GetAdminCaseUseCaseDep = Annotated[GetAdminCaseUseCase, Depends(get_admin_case_use_case)]


def triage_admin_case_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    media: MediaReader = Depends(get_media_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> TriageAdminCaseUseCase:
    return TriageAdminCaseUseCase(
        *_admin_case_parts(session),
        people,
        accounts,
        media,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


TriageAdminCaseUseCaseDep = Annotated[TriageAdminCaseUseCase, Depends(triage_admin_case_use_case)]


def assign_admin_case_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    credentials: StaffCredentialReader = Depends(get_staff_credential_reader),
    media: MediaReader = Depends(get_media_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> AssignAdminCaseUseCase:
    return AssignAdminCaseUseCase(
        *_admin_case_parts(session),
        people,
        accounts,
        credentials,
        media,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


AssignAdminCaseUseCaseDep = Annotated[AssignAdminCaseUseCase, Depends(assign_admin_case_use_case)]


def list_assignable_staff_use_case(
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    credentials: StaffCredentialReader = Depends(get_staff_credential_reader),
) -> ListAssignableStaffUseCase:
    return ListAssignableStaffUseCase(accounts, credentials, people)


ListAssignableStaffUseCaseDep = Annotated[
    ListAssignableStaffUseCase, Depends(list_assignable_staff_use_case)
]


def register_admin_case_use_case(
    session: AsyncSession = Depends(get_db),
    target_readers: Mapping[str, ModerationTargetReader] = Depends(get_moderation_target_readers),
    media: MediaAttachmentService = Depends(get_media_attachment_service),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> RegisterAdminCaseUseCase:
    return RegisterAdminCaseUseCase(
        SqlAlchemyReportCaseRepository(session),
        SqlAlchemyCaseNumberRepository(session),
        target_readers,
        media,
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


RegisterAdminCaseUseCaseDep = Annotated[
    RegisterAdminCaseUseCase, Depends(register_admin_case_use_case)
]


def record_police_report_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> RecordPoliceReportUseCase:
    return RecordPoliceReportUseCase(
        SqlAlchemyAdminCaseRepository(session),
        people,
        accounts,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


RecordPoliceReportUseCaseDep = Annotated[
    RecordPoliceReportUseCase, Depends(record_police_report_use_case)
]


def create_admin_action_use_case(
    session: AsyncSession = Depends(get_db),
    target_readers: Mapping[str, ModerationTargetReader] = Depends(get_moderation_target_readers),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> CreateAdminActionUseCase:
    return CreateAdminActionUseCase(
        SqlAlchemyAdminCaseRepository(session),
        SqlAlchemyModerationActionRepository(session),
        SqlAlchemyAdminActionRepository(session),
        SqlAlchemyAutomatedDecisionRepository(session),
        target_readers,
        people,
        accounts,
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


CreateAdminActionUseCaseDep = Annotated[
    CreateAdminActionUseCase, Depends(create_admin_action_use_case)
]


def get_admin_action_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
) -> GetAdminActionUseCase:
    return GetAdminActionUseCase(SqlAlchemyAdminActionRepository(session), people, accounts)


GetAdminActionUseCaseDep = Annotated[GetAdminActionUseCase, Depends(get_admin_action_use_case)]


def list_admin_actions_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
) -> ListAdminActionsUseCase:
    return ListAdminActionsUseCase(SqlAlchemyAdminActionRepository(session), people, accounts)


ListAdminActionsUseCaseDep = Annotated[
    ListAdminActionsUseCase, Depends(list_admin_actions_use_case)
]


def reply_to_admin_case_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    media: MediaReader = Depends(get_media_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ReplyToAdminCaseUseCase:
    return ReplyToAdminCaseUseCase(
        *_admin_case_parts(session),
        SqlAlchemyReplyTemplateRepository(session),
        people,
        accounts,
        media,
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
        SqlAlchemyModerationActionRepository(session),
    )


ReplyToAdminCaseUseCaseDep = Annotated[
    ReplyToAdminCaseUseCase, Depends(reply_to_admin_case_use_case)
]


def decide_admin_appeal_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    media: MediaReader = Depends(get_media_reader),
    attachments: MediaAttachmentService = Depends(get_media_attachment_service),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> DecideAdminAppealUseCase:
    return DecideAdminAppealUseCase(
        *_admin_case_parts(session),
        SqlAlchemyModerationActionRepository(session),
        SqlAlchemyAutomatedDecisionRepository(session),
        SqlAlchemyCaseClosingRepository(session),
        SqlAlchemyReplyTemplateRepository(session),
        people,
        accounts,
        media,
        attachments,
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


DecideAdminAppealUseCaseDep = Annotated[
    DecideAdminAppealUseCase, Depends(decide_admin_appeal_use_case)
]


def list_admin_stop_words_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
) -> ListAdminStopWordsUseCase:
    return ListAdminStopWordsUseCase(SqlAlchemyStopWordRepository(session), people, accounts)


ListAdminStopWordsUseCaseDep = Annotated[
    ListAdminStopWordsUseCase, Depends(list_admin_stop_words_use_case)
]


def _stop_word_write_parts(
    session: AsyncSession,
    people: PersonReader,
    accounts: AccountReader,
    cache: StopWordCache,
    outbox: EventOutbox,
    audit: AdminAuditContext,
) -> tuple[
    SqlAlchemyStopWordRepository,
    PersonReader,
    AccountReader,
    StopWordCache,
    EventOutbox,
    AdminAuditContext,
    AsyncSession,
    SqlAlchemyUnitOfWork,
]:
    return (
        SqlAlchemyStopWordRepository(session),
        people,
        accounts,
        cache,
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


def create_admin_stop_word_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    cache: StopWordCache = Depends(get_stop_word_cache),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> CreateAdminStopWordUseCase:
    return CreateAdminStopWordUseCase(
        *_stop_word_write_parts(session, people, accounts, cache, outbox, audit)
    )


CreateAdminStopWordUseCaseDep = Annotated[
    CreateAdminStopWordUseCase, Depends(create_admin_stop_word_use_case)
]


def update_admin_stop_word_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    cache: StopWordCache = Depends(get_stop_word_cache),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> UpdateAdminStopWordUseCase:
    return UpdateAdminStopWordUseCase(
        *_stop_word_write_parts(session, people, accounts, cache, outbox, audit)
    )


UpdateAdminStopWordUseCaseDep = Annotated[
    UpdateAdminStopWordUseCase, Depends(update_admin_stop_word_use_case)
]


def archive_admin_stop_word_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    cache: StopWordCache = Depends(get_stop_word_cache),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ArchiveAdminStopWordUseCase:
    return ArchiveAdminStopWordUseCase(
        *_stop_word_write_parts(session, people, accounts, cache, outbox, audit)
    )


ArchiveAdminStopWordUseCaseDep = Annotated[
    ArchiveAdminStopWordUseCase, Depends(archive_admin_stop_word_use_case)
]


def resolve_age_check_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ResolveAgeCheckUseCase:
    actions = SqlAlchemyModerationActionRepository(session)
    return ResolveAgeCheckUseCase(
        actions,
        actions,
        SqlAlchemyAdminActionRepository(session),
        people,
        accounts,
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


ResolveAgeCheckUseCaseDep = Annotated[ResolveAgeCheckUseCase, Depends(resolve_age_check_use_case)]


def list_admin_automated_decisions_use_case(
    session: AsyncSession = Depends(get_db),
) -> ListAdminAutomatedDecisionsUseCase:
    return ListAdminAutomatedDecisionsUseCase(SqlAlchemyAutomatedDecisionRepository(session))


ListAdminAutomatedDecisionsUseCaseDep = Annotated[
    ListAdminAutomatedDecisionsUseCase, Depends(list_admin_automated_decisions_use_case)
]


def get_invitation_file_use_case(
    session: AsyncSession = Depends(get_db),
    invitations: InvitationAdminReader = Depends(get_invitation_admin_reader),
    events: EventReader = Depends(get_event_reader),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> GetInvitationFileUseCase:
    return GetInvitationFileUseCase(
        SqlAlchemyInvitationFileRepository(session),
        invitations,
        events,
        people,
        accounts,
        audit,
    )


GetInvitationFileUseCaseDep = Annotated[
    GetInvitationFileUseCase, Depends(get_invitation_file_use_case)
]


def resolve_invitation_file_use_case(
    session: AsyncSession = Depends(get_db),
    invitations: InvitationAdminReader = Depends(get_invitation_admin_reader),
    events: EventReader = Depends(get_event_reader),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ResolveInvitationFileUseCase:
    return ResolveInvitationFileUseCase(
        SqlAlchemyInvitationFileRepository(session),
        SqlAlchemyAdminCaseRepository(session),
        SqlAlchemyModerationActionRepository(session),
        SqlAlchemyAutomatedDecisionRepository(session),
        SqlAlchemyReplyTemplateRepository(session),
        invitations,
        events,
        people,
        accounts,
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


ResolveInvitationFileUseCaseDep = Annotated[
    ResolveInvitationFileUseCase, Depends(resolve_invitation_file_use_case)
]
