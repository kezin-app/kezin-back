from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.common.contracts.identity import IdentityProvider
from app.common.contracts.sessions import IssuedTokens, SessionDevice
from app.common.pagination.schemas import PaginationMeta
from app.modules.users.domain.entities import (
    AccountSettings,
    DocumentVersion,
    PhoneNumber,
    User,
    UserProfile,
)
from app.modules.users.domain.enums import (
    ConsentType,
    FeedMode,
    InterfaceLanguage,
    UserRole,
    UserStatus,
)


@dataclass(slots=True)
class UserDto:
    id: UUID
    email: str
    role: UserRole
    status: UserStatus
    is_verified: bool
    created_at: datetime
    is_user_data_uploaded: bool

    @classmethod
    def from_entity(cls, user: User) -> UserDto:
        return cls(
            id=user.id,
            email=user.email,
            role=user.role,
            status=user.status,
            is_verified=user.is_verified,
            created_at=user.created_at,
            is_user_data_uploaded=user.is_user_data_uploaded,
        )


@dataclass(slots=True)
class UsersPageDto:
    items: list[UserDto]
    pagination: PaginationMeta


@dataclass(slots=True)
class UserProfileDto:
    user_id: UUID
    full_name: str
    phone_number: PhoneNumber | None
    avatar_url: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None

    @classmethod
    def from_entity(cls, profile: UserProfile) -> UserProfileDto:
        return cls(
            user_id=profile.user_id,
            full_name=profile.full_name,
            phone_number=profile.phone_number,
            avatar_url=profile.avatar_url,
            created_at=profile.created_at,
            updated_at=profile.updated_at,
            completed_at=profile.completed_at,
        )


@dataclass(frozen=True, slots=True)
class RegisterUserCommand:
    """`users_register_user` input; `language` is the request's resolved language."""

    registration_token: str
    c5_granted: bool
    documents: tuple[DocumentVersion, ...]
    date_of_birth: date
    display_name: str
    interest_ids: tuple[UUID, ...]
    city_id: UUID
    device: SessionDevice
    language: str


@dataclass(frozen=True, slots=True)
class RegisteredUserDto:
    user_id: UUID
    tokens: IssuedTokens


@dataclass(frozen=True, slots=True)
class AcknowledgmentStateDto:
    """Whether the acknowledgment of a type is current, and the versions it links to."""

    is_current: bool
    required_documents: tuple[DocumentVersion, ...]


@dataclass(frozen=True, slots=True)
class PendingConsentDto:
    """A consent document the user must accept again (users.md §2.2)."""

    consent_type: ConsentType
    document: DocumentVersion
    title: str
    effective_at: datetime
    document_id: UUID


@dataclass(frozen=True, slots=True)
class CurrentUserDto:
    """`users_get_current_user` output; `avatar` is always null until the media epic."""

    user_id: UUID
    status: UserStatus
    display_name: str
    phone: str | None
    phone_verified: bool
    sign_in_methods: tuple[IdentityProvider, ...]
    settings: AccountSettings
    participant_acknowledgment: AcknowledgmentStateDto
    organizer_acknowledgment: AcknowledgmentStateDto
    pending_consents: tuple[PendingConsentDto, ...]
    is_commercial: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class UpdateSettingsCommand:
    """`users_update_settings` input; a `None` field is not in the request.
    `request_language` is the request's resolved language."""

    interface_language: InterfaceLanguage | None
    feed_mode: FeedMode | None
    request_language: str
