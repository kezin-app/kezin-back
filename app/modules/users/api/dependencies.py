from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.identity import RegistrationIdentityService
from app.common.contracts.legal_documents import LegalDocumentVersionReader
from app.common.contracts.sessions import SessionService
from app.common.contracts.text_screening import TextScreeningService
from app.common.events.outbox import EventOutbox
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_catalog_reader,
    get_event_outbox,
    get_legal_document_version_reader,
    get_registration_identity_service,
    get_session_service,
    get_text_screening_service,
    get_user_repository,
)
from app.modules.users.application.use_cases.create_user_preferences import (
    CreateUserPreferencesUseCase,
)
from app.modules.users.application.use_cases.create_user_profile import CreateUserProfileUseCase
from app.modules.users.application.use_cases.get_current_user import GetCurrentUserUseCase
from app.modules.users.application.use_cases.get_current_user_profile import (
    GetCurrentUserProfileUseCase,
)
from app.modules.users.application.use_cases.get_user_by_id import GetUserByIdUseCase
from app.modules.users.application.use_cases.get_user_preferences import GetUserPreferencesUseCase
from app.modules.users.application.use_cases.get_user_profile_by_id import GetUserProfileByIdUseCase
from app.modules.users.application.use_cases.list_users import ListUsersUseCase
from app.modules.users.application.use_cases.register_user import RegisterUserUseCase
from app.modules.users.application.use_cases.remove_user_avatar import RemoveUserAvatarUseCase
from app.modules.users.application.use_cases.update_user_avatar import UpdateUserAvatarUseCase
from app.modules.users.application.use_cases.update_user_preferences import (
    UpdateUserPreferencesUseCase,
)
from app.modules.users.application.use_cases.update_user_profile import UpdateUserProfileUseCase
from app.modules.users.domain.interfaces.integrations import AvatarStorage
from app.modules.users.domain.interfaces.repositories import UserRepository
from app.modules.users.infrastructure.integrations.local_avatar_storage import LocalAvatarStorage
from app.modules.users.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyIdentityFlagRepository,
    SqlAlchemyRegistrationRepository,
)


def get_avatar_storage() -> AvatarStorage:
    return LocalAvatarStorage()


def list_users_use_case(repo: UserRepository = Depends(get_user_repository)) -> ListUsersUseCase:
    return ListUsersUseCase(repo)


def get_user_by_id_use_case(
    repo: UserRepository = Depends(get_user_repository),
) -> GetUserByIdUseCase:
    return GetUserByIdUseCase(repo)


def get_user_profile_by_id_use_case(
    repo: UserRepository = Depends(get_user_repository),
) -> GetUserProfileByIdUseCase:
    return GetUserProfileByIdUseCase(repo)


def get_current_user_use_case(
    repo: UserRepository = Depends(get_user_repository),
) -> GetCurrentUserUseCase:
    return GetCurrentUserUseCase(repo)


def get_current_user_profile_use_case(
    repo: UserRepository = Depends(get_user_repository),
) -> GetCurrentUserProfileUseCase:
    return GetCurrentUserProfileUseCase(repo)


def create_user_profile_use_case(
    session: AsyncSession = Depends(get_db),
    repo: UserRepository = Depends(get_user_repository),
) -> CreateUserProfileUseCase:
    return CreateUserProfileUseCase(repo, SqlAlchemyUnitOfWork(session))


def update_user_profile_use_case(
    session: AsyncSession = Depends(get_db),
    repo: UserRepository = Depends(get_user_repository),
) -> UpdateUserProfileUseCase:
    return UpdateUserProfileUseCase(repo, SqlAlchemyUnitOfWork(session))


def update_user_avatar_use_case(
    session: AsyncSession = Depends(get_db),
    repo: UserRepository = Depends(get_user_repository),
    storage: AvatarStorage = Depends(get_avatar_storage),
) -> UpdateUserAvatarUseCase:
    return UpdateUserAvatarUseCase(repo, storage, SqlAlchemyUnitOfWork(session))


def remove_user_avatar_use_case(
    session: AsyncSession = Depends(get_db),
    repo: UserRepository = Depends(get_user_repository),
    storage: AvatarStorage = Depends(get_avatar_storage),
) -> RemoveUserAvatarUseCase:
    return RemoveUserAvatarUseCase(repo, storage, SqlAlchemyUnitOfWork(session))


def get_user_preferences_use_case(
    repo: UserRepository = Depends(get_user_repository),
) -> GetUserPreferencesUseCase:
    return GetUserPreferencesUseCase(repo)


def create_user_preferences_use_case(
    session: AsyncSession = Depends(get_db),
    repo: UserRepository = Depends(get_user_repository),
) -> CreateUserPreferencesUseCase:
    return CreateUserPreferencesUseCase(repo, SqlAlchemyUnitOfWork(session))


def update_user_preferences_use_case(
    session: AsyncSession = Depends(get_db),
    repo: UserRepository = Depends(get_user_repository),
) -> UpdateUserPreferencesUseCase:
    return UpdateUserPreferencesUseCase(repo, SqlAlchemyUnitOfWork(session))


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


RegisterUserUseCaseDep = Annotated[RegisterUserUseCase, Depends(register_user_use_case)]
ListUsersUseCaseDep = Annotated[ListUsersUseCase, Depends(list_users_use_case)]
GetUserByIdUseCaseDep = Annotated[GetUserByIdUseCase, Depends(get_user_by_id_use_case)]
GetUserProfileByIdUseCaseDep = Annotated[
    GetUserProfileByIdUseCase,
    Depends(get_user_profile_by_id_use_case),
]
GetCurrentUserUseCaseDep = Annotated[GetCurrentUserUseCase, Depends(get_current_user_use_case)]
GetCurrentUserProfileUseCaseDep = Annotated[
    GetCurrentUserProfileUseCase,
    Depends(get_current_user_profile_use_case),
]
CreateUserProfileUseCaseDep = Annotated[
    CreateUserProfileUseCase, Depends(create_user_profile_use_case)
]
UpdateUserProfileUseCaseDep = Annotated[
    UpdateUserProfileUseCase, Depends(update_user_profile_use_case)
]
UpdateUserAvatarUseCaseDep = Annotated[
    UpdateUserAvatarUseCase, Depends(update_user_avatar_use_case)
]
RemoveUserAvatarUseCaseDep = Annotated[
    RemoveUserAvatarUseCase, Depends(remove_user_avatar_use_case)
]
GetUserPreferencesUseCaseDep = Annotated[
    GetUserPreferencesUseCase, Depends(get_user_preferences_use_case)
]
CreateUserPreferencesUseCaseDep = Annotated[
    CreateUserPreferencesUseCase, Depends(create_user_preferences_use_case)
]
UpdateUserPreferencesUseCaseDep = Annotated[
    UpdateUserPreferencesUseCase, Depends(update_user_preferences_use_case)
]
