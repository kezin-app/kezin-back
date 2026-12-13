from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import APIRouter, FastAPI
from redis.asyncio import Redis

from app.common.exceptions.handlers import register_exception_handlers
from app.common.idempotency.dependency import validate_idempotency_scopes
from app.core.config import get_settings
from app.core.database import create_engine, create_session_maker
from app.core.dependencies import (
    build_event_registry,
    build_export_providers,
    build_subscriber_registry,
    validate_moderation_target_readers,
)
from app.core.error_registry import build_error_registry
from app.core.health import router as health_router
from app.core.logging import configure_logging
from app.core.middleware import configure_openapi, register_middlewares
from app.core.storage import open_object_storage
from app.modules.analytics.api.admin_funnel_router import router as admin_funnel_router
from app.modules.analytics.api.admin_metrics_router import router as admin_metrics_router
from app.modules.analytics.api.admin_regulator_router import router as admin_regulator_router
from app.modules.analytics.api.router import router as analytics_router
from app.modules.app_configs.api.admin_app_config_router import (
    router as admin_app_config_router,
)
from app.modules.app_configs.api.router import router as app_configs_router
from app.modules.attendances.api.admin_attendance_router import (
    router as admin_attendance_router,
)
from app.modules.attendances.api.router import router as attendances_router
from app.modules.audits.api.router import router as audits_router
from app.modules.auth.api.router import router as auth_router
from app.modules.auth.api.router import staff_router as staff_auth_router
from app.modules.blocks.api.admin_blocks_router import router as admin_blocks_router
from app.modules.blocks.api.router import router as blocks_router
from app.modules.catalogs.api.router import router as catalogs_router
from app.modules.chats.api.dependencies import build_chat_socket_hub
from app.modules.chats.api.router import router as chats_router
from app.modules.events.api.admin_events_router import router as admin_events_router
from app.modules.events.api.router import router as events_router
from app.modules.geo.api.admin_geo_router import router as admin_geo_router
from app.modules.geo.api.router import router as geo_router
from app.modules.incidents.api.admin_incident_authority_notice_router import (
    router as admin_incident_authority_notice_router,
)
from app.modules.incidents.api.admin_incident_close_router import (
    router as admin_incident_close_router,
)
from app.modules.incidents.api.admin_incident_steps_router import (
    router as admin_incident_steps_router,
)
from app.modules.incidents.api.admin_incident_user_notices_router import (
    router as admin_incident_user_notices_router,
)
from app.modules.incidents.api.admin_incidents_router import router as admin_incidents_router
from app.modules.invitations.api.router import router as invitations_router
from app.modules.legal_documents.api.admin_legal_documents_router import (
    router as admin_legal_documents_router,
)
from app.modules.legal_documents.api.router import router as legal_documents_router
from app.modules.media.api.admin_media_router import router as admin_media_router
from app.modules.media.api.router import router as media_router
from app.modules.notifications.api.admin_staff_alerts_router import (
    router as admin_staff_alerts_router,
)
from app.modules.notifications.api.admin_staff_push_tokens_router import (
    router as admin_staff_push_tokens_router,
)
from app.modules.notifications.api.router import router as notifications_router
from app.modules.participations.api.admin_participations_router import (
    router as admin_participations_router,
)
from app.modules.participations.api.router import router as participations_router
from app.modules.places.api.admin_places_router import router as admin_places_router
from app.modules.places.api.router import router as places_router
from app.modules.plans.api.router import router as plans_router
from app.modules.reports.api.admin_report_actions_router import (
    router as admin_report_actions_router,
)
from app.modules.reports.api.admin_report_cases_router import router as admin_report_cases_router
from app.modules.reports.api.admin_report_invitation_files_router import (
    router as admin_report_invitation_files_router,
)
from app.modules.reports.api.admin_report_queue_router import router as admin_report_queue_router
from app.modules.reports.api.admin_report_stop_words_router import (
    router as admin_report_stop_words_router,
)
from app.modules.reports.api.router import appeals_router as appeals_router
from app.modules.reports.api.router import router as reports_router
from app.modules.requests.api.router import router as requests_router
from app.modules.users.api.admin_age_reviews_router import router as admin_age_reviews_router
from app.modules.users.api.admin_deletions_router import router as admin_deletions_router
from app.modules.users.api.admin_holds_router import router as admin_holds_router
from app.modules.users.api.admin_requests_router import router as admin_requests_router
from app.modules.users.api.admin_staff_router import router as admin_staff_router
from app.modules.users.api.admin_users_router import router as admin_users_router
from app.modules.users.api.router import router as users_router

API_PREFIX = "/v1"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    # Every resource is released in reverse order on any exit, including a failed startup.
    async with AsyncExitStack() as resources:
        engine = create_engine(
            settings.database_url_async,
            connect_timeout=settings.database_connect_timeout,
        )
        resources.push_async_callback(engine.dispose)
        app.state.engine = engine
        app.state.session_maker = create_session_maker(engine)
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        resources.push_async_callback(redis.aclose)
        app.state.redis = redis
        app.state.chat_socket_hub = build_chat_socket_hub(redis)
        resources.push_async_callback(app.state.chat_socket_hub.aclose)
        app.state.object_storage = await resources.enter_async_context(
            open_object_storage(settings),
        )
        yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    application = FastAPI(
        title=settings.app_title,
        description=settings.app_description,
        lifespan=lifespan,
    )
    event_registry = build_event_registry()
    application.state.event_registry = event_registry
    application.state.subscriber_registry = build_subscriber_registry(event_registry)
    # Fails the start while a module that must contribute to the data export has no provider.
    build_export_providers()

    error_boundary = register_exception_handlers(application, build_error_registry())
    register_middlewares(
        application,
        cors_allowed_origins=settings.cors_origins,
        cors_allow_credentials=settings.cors_allow_credentials,
        max_request_body_bytes=settings.max_request_body_bytes,
        error_boundary=error_boundary,
    )
    application.include_router(health_router)
    api_router = APIRouter(prefix=API_PREFIX)
    api_router.include_router(auth_router)
    api_router.include_router(staff_auth_router)
    api_router.include_router(users_router)
    api_router.include_router(admin_users_router)
    api_router.include_router(admin_age_reviews_router)
    api_router.include_router(admin_holds_router)
    api_router.include_router(admin_staff_router)
    api_router.include_router(admin_requests_router)
    api_router.include_router(admin_deletions_router)
    api_router.include_router(admin_events_router)
    api_router.include_router(legal_documents_router)
    api_router.include_router(admin_legal_documents_router)
    api_router.include_router(geo_router)
    api_router.include_router(admin_geo_router)
    api_router.include_router(media_router)
    api_router.include_router(admin_media_router)
    api_router.include_router(app_configs_router)
    api_router.include_router(admin_app_config_router)
    api_router.include_router(catalogs_router)
    api_router.include_router(blocks_router)
    api_router.include_router(admin_blocks_router)
    api_router.include_router(places_router)
    api_router.include_router(admin_places_router)
    api_router.include_router(admin_attendance_router)
    api_router.include_router(audits_router)
    api_router.include_router(reports_router)
    api_router.include_router(requests_router)
    api_router.include_router(appeals_router)
    api_router.include_router(admin_report_queue_router)
    api_router.include_router(admin_report_cases_router)
    api_router.include_router(admin_report_actions_router)
    api_router.include_router(admin_report_invitation_files_router)
    api_router.include_router(admin_report_stop_words_router)
    api_router.include_router(events_router)
    api_router.include_router(invitations_router)
    api_router.include_router(attendances_router)
    api_router.include_router(participations_router)
    api_router.include_router(admin_participations_router)
    api_router.include_router(notifications_router)
    api_router.include_router(admin_staff_alerts_router)
    api_router.include_router(admin_staff_push_tokens_router)
    api_router.include_router(chats_router)
    api_router.include_router(plans_router)
    api_router.include_router(analytics_router)
    api_router.include_router(admin_metrics_router)
    api_router.include_router(admin_regulator_router)
    api_router.include_router(admin_funnel_router)
    api_router.include_router(admin_incidents_router)
    api_router.include_router(admin_incident_steps_router)
    api_router.include_router(admin_incident_authority_notice_router)
    api_router.include_router(admin_incident_user_notices_router)
    api_router.include_router(admin_incident_close_router)
    application.include_router(api_router)
    validate_idempotency_scopes(application.routes)
    validate_moderation_target_readers()
    configure_openapi(application)
    return application


app = create_app()
