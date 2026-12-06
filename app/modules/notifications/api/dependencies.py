from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.contracts.event_facts import EventReader
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_admin_audit_context,
    get_event_reader,
    get_push_token_cipher,
)
from app.modules.notifications.application.use_cases.delete_push_token import (
    DeletePushTokenUseCase,
)
from app.modules.notifications.application.use_cases.delete_staff_push_token import (
    DeleteStaffPushTokenUseCase,
)
from app.modules.notifications.application.use_cases.get_settings import GetSettingsUseCase
from app.modules.notifications.application.use_cases.get_unread_count import (
    GetUnreadCountUseCase,
)
from app.modules.notifications.application.use_cases.list_notifications import (
    ListNotificationsUseCase,
)
from app.modules.notifications.application.use_cases.list_staff_alerts import (
    ListStaffAlertsUseCase,
)
from app.modules.notifications.application.use_cases.mark_all_read import MarkAllReadUseCase
from app.modules.notifications.application.use_cases.mark_notification_read import (
    MarkNotificationReadUseCase,
)
from app.modules.notifications.application.use_cases.mark_staff_alert_read import (
    MarkStaffAlertReadUseCase,
)
from app.modules.notifications.application.use_cases.register_push_token import (
    RegisterPushTokenUseCase,
)
from app.modules.notifications.application.use_cases.register_staff_push_token import (
    RegisterStaffPushTokenUseCase,
)
from app.modules.notifications.application.use_cases.update_settings import UpdateSettingsUseCase
from app.modules.notifications.domain.interfaces.integrations import PushTokenCipher
from app.modules.notifications.infrastructure.integrations.sha256_push_token_hasher import (
    Sha256PushTokenHasher,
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
from app.modules.notifications.infrastructure.persistence.sqlalchemy_staff_alert_inbox_repository import (
    SqlAlchemyStaffAlertInboxRepository,
)
from app.modules.notifications.infrastructure.persistence.sqlalchemy_staff_push_token_repository import (
    SqlAlchemyStaffPushTokenRepository,
)


def get_settings_use_case(session: AsyncSession = Depends(get_db)) -> GetSettingsUseCase:
    return GetSettingsUseCase(SqlAlchemySettingRepository(session))


GetSettingsUseCaseDep = Annotated[GetSettingsUseCase, Depends(get_settings_use_case)]


def update_settings_use_case(session: AsyncSession = Depends(get_db)) -> UpdateSettingsUseCase:
    return UpdateSettingsUseCase(
        SqlAlchemySettingRepository(session), SqlAlchemyUnitOfWork(session)
    )


UpdateSettingsUseCaseDep = Annotated[UpdateSettingsUseCase, Depends(update_settings_use_case)]


def register_push_token_use_case(
    session: AsyncSession = Depends(get_db),
    cipher: PushTokenCipher = Depends(get_push_token_cipher),
) -> RegisterPushTokenUseCase:
    return RegisterPushTokenUseCase(
        SqlAlchemyPushTokenRepository(session),
        cipher,
        Sha256PushTokenHasher(),
        SqlAlchemyUnitOfWork(session),
    )


RegisterPushTokenUseCaseDep = Annotated[
    RegisterPushTokenUseCase, Depends(register_push_token_use_case)
]


def delete_push_token_use_case(session: AsyncSession = Depends(get_db)) -> DeletePushTokenUseCase:
    return DeletePushTokenUseCase(
        SqlAlchemyPushTokenRepository(session), SqlAlchemyUnitOfWork(session)
    )


DeletePushTokenUseCaseDep = Annotated[DeletePushTokenUseCase, Depends(delete_push_token_use_case)]


def list_notifications_use_case(
    session: AsyncSession = Depends(get_db),
    events: EventReader = Depends(get_event_reader),
) -> ListNotificationsUseCase:
    return ListNotificationsUseCase(SqlAlchemyNotificationRepository(session), events)


ListNotificationsUseCaseDep = Annotated[
    ListNotificationsUseCase, Depends(list_notifications_use_case)
]


def get_unread_count_use_case(session: AsyncSession = Depends(get_db)) -> GetUnreadCountUseCase:
    return GetUnreadCountUseCase(SqlAlchemyNotificationRepository(session))


GetUnreadCountUseCaseDep = Annotated[GetUnreadCountUseCase, Depends(get_unread_count_use_case)]


def mark_notification_read_use_case(
    session: AsyncSession = Depends(get_db),
) -> MarkNotificationReadUseCase:
    return MarkNotificationReadUseCase(
        SqlAlchemyNotificationRepository(session), SqlAlchemyUnitOfWork(session)
    )


MarkNotificationReadUseCaseDep = Annotated[
    MarkNotificationReadUseCase, Depends(mark_notification_read_use_case)
]


def mark_all_read_use_case(session: AsyncSession = Depends(get_db)) -> MarkAllReadUseCase:
    return MarkAllReadUseCase(
        SqlAlchemyNotificationRepository(session), SqlAlchemyUnitOfWork(session)
    )


MarkAllReadUseCaseDep = Annotated[MarkAllReadUseCase, Depends(mark_all_read_use_case)]


def list_staff_alerts_use_case(session: AsyncSession = Depends(get_db)) -> ListStaffAlertsUseCase:
    return ListStaffAlertsUseCase(SqlAlchemyStaffAlertInboxRepository(session))


ListStaffAlertsUseCaseDep = Annotated[ListStaffAlertsUseCase, Depends(list_staff_alerts_use_case)]


def mark_staff_alert_read_use_case(
    session: AsyncSession = Depends(get_db),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> MarkStaffAlertReadUseCase:
    return MarkStaffAlertReadUseCase(
        SqlAlchemyStaffAlertInboxRepository(session),
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


MarkStaffAlertReadUseCaseDep = Annotated[
    MarkStaffAlertReadUseCase, Depends(mark_staff_alert_read_use_case)
]


def register_staff_push_token_use_case(
    session: AsyncSession = Depends(get_db),
    cipher: PushTokenCipher = Depends(get_push_token_cipher),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> RegisterStaffPushTokenUseCase:
    return RegisterStaffPushTokenUseCase(
        SqlAlchemyStaffPushTokenRepository(session),
        cipher,
        Sha256PushTokenHasher(),
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


RegisterStaffPushTokenUseCaseDep = Annotated[
    RegisterStaffPushTokenUseCase, Depends(register_staff_push_token_use_case)
]


def delete_staff_push_token_use_case(
    session: AsyncSession = Depends(get_db),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> DeleteStaffPushTokenUseCase:
    return DeleteStaffPushTokenUseCase(
        SqlAlchemyStaffPushTokenRepository(session),
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


DeleteStaffPushTokenUseCaseDep = Annotated[
    DeleteStaffPushTokenUseCase, Depends(delete_staff_push_token_use_case)
]
