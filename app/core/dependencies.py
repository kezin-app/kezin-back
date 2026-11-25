from collections.abc import Iterable, Mapping

from fastapi import Depends, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.redis_store import RedisAccessStateStore
from app.common.authorization.repositories import (
    AccessStateStore,
    AuthorizationIdentityRepository,
    SessionRevocationRepository,
)
from app.common.contracts.account_merge import AccountMergeService
from app.common.contracts.accounts import AccountReader
from app.common.contracts.consents import ConsentStatusReader
from app.common.contracts.people import PersonReader
from app.common.events.envelope import EventDefinition
from app.common.events.outbox import EventOutbox
from app.common.events.registry import EventRegistry, SubscriberRegistry
from app.common.events.subscriber import Subscriber
from app.common.integrations.geocoding import GeocodingProvider
from app.common.integrations.push import PushProvider
from app.common.integrations.sms import SmsProvider
from app.core.config import get_settings
from app.core.database import get_db
from app.core.integrations.providers import (
    build_geocoding_provider,
    build_push_provider,
    build_sms_provider,
)
from app.core.outbox.store import OutboxStore
from app.core.redis import get_redis
from app.modules.auth.domain.repositories import AuthRepository
from app.modules.auth.infrastructure.sqlalchemy_repositories import SqlAlchemyAuthRepository
from app.modules.users.application.ports.account_merge_service import InterimAccountMergeService
from app.modules.users.domain.repositories import UserRepository
from app.modules.users.infrastructure.account_reader import InterimAccountReader
from app.modules.users.infrastructure.consent_status_reader import InterimConsentStatusReader
from app.modules.users.infrastructure.person_reader import InterimPersonReader
from app.modules.users.infrastructure.sqlalchemy_repositories import SqlAlchemyUserRepository


def get_auth_repository(session: AsyncSession = Depends(get_db)) -> AuthRepository:
    return SqlAlchemyAuthRepository(session)


def get_user_repository(session: AsyncSession = Depends(get_db)) -> UserRepository:
    return SqlAlchemyUserRepository(session)


def get_authorization_identity_repository(
    session: AsyncSession = Depends(get_db),
) -> AuthorizationIdentityRepository:
    return SqlAlchemyUserRepository(session)


def get_session_revocation_repository(
    session: AsyncSession = Depends(get_db),
) -> SessionRevocationRepository:
    return SqlAlchemyAuthRepository(session)


def get_access_state_store(redis: Redis = Depends(get_redis)) -> AccessStateStore:
    return RedisAccessStateStore(redis)


# Cross-module ports (AD-3), Protocols in `app/common/contracts`. The users ports auth consumes
# are bound to the interim users adapters until the users epic replaces them (auth-design.md).
# Readers are built per request over the request session; writing ports take the caller's
# session as an argument.
def get_account_reader(session: AsyncSession = Depends(get_db)) -> AccountReader:
    return InterimAccountReader(session)


def get_consent_status_reader() -> ConsentStatusReader:
    return InterimConsentStatusReader()


def get_account_merge_service() -> AccountMergeService:
    return InterimAccountMergeService(SqlAlchemyUserRepository)


def get_person_reader(session: AsyncSession = Depends(get_db)) -> PersonReader:
    return InterimPersonReader(session)


# Outbox composition (AD-4). A module declares the events it emits as `EventDefinition`s and its
# reactions as `Subscriber`s; both are listed here and nowhere else. The API and the worker
# build the registries at startup, and a defect in them stops the process.
MODULE_EVENTS: Mapping[str, tuple[EventDefinition, ...]] = {}


def build_subscribers() -> tuple[Subscriber, ...]:
    return ()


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
def get_sms_provider() -> SmsProvider:
    return build_sms_provider(get_settings().sms_provider)


def get_push_provider() -> PushProvider:
    return build_push_provider(get_settings().push_provider)


def get_geocoding_provider() -> GeocodingProvider:
    return build_geocoding_provider(get_settings().geocoding_provider)
