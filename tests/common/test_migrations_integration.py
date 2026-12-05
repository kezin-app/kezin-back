import asyncio
from collections.abc import Generator
from typing import Any

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import make_url, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from migrations.third_party import PROCRASTINATE_OBJECT_PREFIX, PROCRASTINATE_TABLES
from tests.migration_helpers import BEFORE_USERS_RETIREMENT, alembic_config

pytestmark = pytest.mark.integration

TEMPLATE_TABLES = {"users"}
RETIRED_TEMPLATE_USERS_TABLES = {"user_profiles", "user_preferences"}
USERS_TABLES = {
    "user_account_holds",
    "user_consent_records",
    "user_acknowledgments",
    "user_identity_flags",
    "user_age_reviews",
    "user_deletions",
    "user_legal_holds",
    "user_data_exports",
    "user_data_subject_requests",
}
RETIRED_TEMPLATE_AUTH_TABLES = {"user_devices", "user_sessions"}

PLATFORM_TABLES = {"idempotency_keys", "outbox_events", "event_inbox", "outbox_dead_letters"}
AUTH_TABLES = {
    "auth_identities",
    "auth_sessions",
    "auth_staff_credentials",
    "auth_user_activity_days",
}
CATALOGS_TABLES = {"catalog_categories", "catalog_cities", "catalog_districts"}
APP_CONFIGS_TABLES = {
    "app_versions",
    "app_map_config",
    "app_parameters",
    "app_working_calendar",
    "app_maintenance_window",
}
LEGAL_DOCUMENTS_TABLES = {"legal_document_versions", "legal_document_texts"}
MEDIA_TABLES = {"media_objects", "media_attachments"}
AUDITS_TABLES = {"audit_action_entries", "audit_access_entries"}
REPORTS_TABLES = {
    "report_case",
    "report_case_status_history",
    "report_case_group",
    "report_target_snapshot",
    "report_case_evidence",
    "report_case_counter",
    "moderation_action",
    "automated_decision",
    "stop_word",
    "report_case_police_reports",
    "report_reply_template",
}
EVENTS_TABLES = {
    "events",
    "event_photos",
    "event_changes",
    "event_state_transitions",
    "event_saves",
}
BLOCKS_TABLES = {"block"}
PLACES_TABLES = {
    "places",
    "place_hours_exceptions",
    "place_photos",
    "place_categories",
}
REQUESTS_TABLES = {"requests", "request_timeline_entries"}
NOTIFICATIONS_TABLES = {
    "notifications",
    "notification_push_tokens",
    "notification_deliveries",
    "notification_settings",
    "notification_staff_alerts",
    "notification_staff_alert_reads",
    "notification_staff_push_tokens",
    "notification_check_off_schedules",
}
ANALYTICS_TABLES = {
    "analytics_daily_counters",
    "analytics_event_metrics",
    "analytics_weekly_metrics",
    "analytics_metrics_state",
    "analytics_kz_daily_counts",
    "analytics_kz_monthly_counts",
    "analytics_threshold_alerts",
}
INVITATIONS_TABLES = {
    "private_links",
    "private_link_redemptions",
    "invitations",
    "invitation_cooldowns",
}
ATTENDANCES_TABLES = {
    "attendance_event_states",
    "attendance_records",
    "attendance_correction_logs",
}
CHATS_TABLES = {"chats", "chat_messages", "chat_read_markers"}
PLANS_TABLES = {"plan_items", "plan_reminders"}
INCIDENTS_TABLES = {"incidents", "incident_steps", "incident_user_notices", "incident_counter"}
PARTICIPATIONS_TABLES = {
    "participations",
    "participation_event_counters",
    "waitlist_entries",
    "attendance_confirmations",
    "restriction_override_logs",
    "reliability_samples",
    "reliability_restrictions",
}
MODEL_TABLES = (
    TEMPLATE_TABLES
    | USERS_TABLES
    | PLATFORM_TABLES
    | AUTH_TABLES
    | CATALOGS_TABLES
    | APP_CONFIGS_TABLES
    | LEGAL_DOCUMENTS_TABLES
    | MEDIA_TABLES
    | AUDITS_TABLES
    | REPORTS_TABLES
    | EVENTS_TABLES
    | BLOCKS_TABLES
    | PLACES_TABLES
    | INVITATIONS_TABLES
    | REQUESTS_TABLES
    | CHATS_TABLES
    | PARTICIPATIONS_TABLES
    | ATTENDANCES_TABLES
    | NOTIFICATIONS_TABLES
    | ANALYTICS_TABLES
    | PLANS_TABLES
    | INCIDENTS_TABLES
)
MIGRATED_TABLES = MODEL_TABLES | PROCRASTINATE_TABLES

_PUBLIC_TABLES = "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
_APPLIED_REVISIONS = "SELECT version_num FROM alembic_version"
_KEY_CONSTRAINT_NAMES = """
    SELECT key.conname
    FROM pg_constraint AS key
    JOIN pg_class AS relation ON relation.oid = key.conrelid
    JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
    WHERE namespace.nspname = 'public'
      AND key.contype IN ('p', 'f')
      AND relation.relname IN (
          'users',
          'user_account_holds', 'user_consent_records', 'user_acknowledgments',
          'user_identity_flags', 'user_age_reviews', 'user_deletions', 'user_legal_holds',
          'user_data_exports', 'user_data_subject_requests',
          'idempotency_keys', 'outbox_events', 'event_inbox', 'outbox_dead_letters',
          'auth_identities', 'auth_sessions', 'auth_staff_credentials',
          'auth_user_activity_days',
          'catalog_categories', 'catalog_cities', 'catalog_districts',
          'app_versions', 'app_map_config', 'app_parameters', 'app_working_calendar',
          'app_maintenance_window',
          'legal_document_versions', 'legal_document_texts',
          'media_objects', 'media_attachments',
          'audit_action_entries', 'audit_access_entries',
          'report_case', 'report_case_status_history', 'report_case_group',
          'report_target_snapshot', 'report_case_evidence', 'report_case_counter',
          'moderation_action', 'automated_decision', 'stop_word',
          'report_case_police_reports', 'report_reply_template',
          'events', 'event_photos', 'event_changes', 'event_state_transitions', 'event_saves',
          'block',
          'places', 'place_hours_exceptions', 'place_photos', 'place_categories',
          'private_links', 'private_link_redemptions', 'invitations', 'invitation_cooldowns',
          'requests', 'request_timeline_entries',
          'chats', 'chat_messages', 'chat_read_markers',
          'participations', 'participation_event_counters', 'waitlist_entries',
          'attendance_confirmations', 'restriction_override_logs', 'reliability_samples',
          'reliability_restrictions',
          'attendance_event_states', 'attendance_records', 'attendance_correction_logs',
          'notifications', 'notification_push_tokens', 'notification_deliveries',
          'notification_settings', 'notification_staff_alerts', 'notification_staff_alert_reads',
          'notification_staff_push_tokens', 'notification_check_off_schedules',
          'analytics_daily_counters', 'analytics_event_metrics', 'analytics_weekly_metrics',
          'analytics_metrics_state', 'analytics_kz_daily_counts', 'analytics_kz_monthly_counts',
          'analytics_threshold_alerts',
          'plan_items', 'plan_reminders',
          'incidents', 'incident_steps', 'incident_user_notices', 'incident_counter'
      )
"""
_KEY_CONSTRAINT_NAMES_OF_RETIRED_TABLES = """
    SELECT key.conname
    FROM pg_constraint AS key
    JOIN pg_class AS relation ON relation.oid = key.conrelid
    JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
    WHERE namespace.nspname = 'public'
      AND key.contype = 'f'
      AND relation.relname IN ('user_devices', 'user_sessions')
"""
_PROCRASTINATE_ROUTINES_AND_TYPES = f"""
    SELECT procedure.proname
    FROM pg_proc AS procedure
    JOIN pg_namespace AS namespace ON namespace.oid = procedure.pronamespace
    WHERE namespace.nspname = 'public'
      AND left(procedure.proname, {len(PROCRASTINATE_OBJECT_PREFIX)})
          = '{PROCRASTINATE_OBJECT_PREFIX}'
    UNION ALL
    SELECT custom_type.typname
    FROM pg_type AS custom_type
    JOIN pg_namespace AS namespace ON namespace.oid = custom_type.typnamespace
    WHERE namespace.nspname = 'public'
      AND left(custom_type.typname, {len(PROCRASTINATE_OBJECT_PREFIX)})
          = '{PROCRASTINATE_OBJECT_PREFIX}'
"""
_POSTGIS_EXTENSION = "SELECT extname FROM pg_extension WHERE extname = 'postgis'"


def _query(database_url: str, statement: str) -> list[Any]:
    async def scenario() -> list[Any]:
        engine = create_async_engine(
            database_url,
            isolation_level="AUTOCOMMIT",
            poolclass=NullPool,
        )
        try:
            async with engine.connect() as connection:
                result = await connection.execute(text(statement))
                return list(result.scalars()) if result.returns_rows else []
        finally:
            await engine.dispose()

    return asyncio.run(scenario())


def _head_revision() -> str:
    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    assert head is not None
    return head


@pytest.fixture()
def empty_database_url(integration_settings: Any) -> Generator[str]:
    maintenance_url = integration_settings.database_url_async
    database_name = f"{integration_settings.database_name}_migrations"
    _query(maintenance_url, f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')
    _query(maintenance_url, f'CREATE DATABASE "{database_name}"')
    try:
        yield (
            make_url(maintenance_url)
            .set(database=database_name)
            .render_as_string(hide_password=False)
        )
    finally:
        _query(maintenance_url, f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')


def test_upgrade_creates_postgis_and_the_template_tables_on_an_empty_database(
    empty_database_url: str,
) -> None:
    assert _query(empty_database_url, _POSTGIS_EXTENSION) == []

    command.upgrade(alembic_config(empty_database_url), "head")

    assert _query(empty_database_url, _POSTGIS_EXTENSION) == ["postgis"]
    assert _query(empty_database_url, "SELECT postgis_version()")
    assert MIGRATED_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))
    assert RETIRED_TEMPLATE_AUTH_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))
    assert RETIRED_TEMPLATE_USERS_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))
    assert _query(empty_database_url, _APPLIED_REVISIONS) == [_head_revision()]


def test_downgrading_the_template_auth_drop_recreates_its_tables(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, BEFORE_USERS_RETIREMENT)

    command.downgrade(config, "0008_auth_sessions_revoked_index")

    tables = set(_query(empty_database_url, _PUBLIC_TABLES))
    assert RETIRED_TEMPLATE_AUTH_TABLES <= tables
    assert {
        "fk_user_devices_user_id_users",
        "fk_user_sessions_user_id_users",
        "fk_user_sessions_user_device_id_user_devices",
    } <= set(_query(empty_database_url, _KEY_CONSTRAINT_NAMES_OF_RETIRED_TABLES))

    command.upgrade(config, "head")

    assert RETIRED_TEMPLATE_AUTH_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))


_POSTGRESQL = postgresql.dialect()


def test_migrated_keys_follow_the_naming_convention(empty_database_url: str) -> None:
    from app.core.database import Base, load_model_metadata

    load_model_metadata()
    expected_names = set()
    for table in Base.metadata.tables.values():
        expected_names.add(f"pk_{table.name}")
        for foreign_key in table.foreign_key_constraints:
            # PostgreSQL shortens a name over 63 characters with a hash; the dialect knows how.
            expected_names.add(_POSTGRESQL.identifier_preparer.format_constraint(foreign_key))

    command.upgrade(alembic_config(empty_database_url), "head")

    assert set(Base.metadata.tables) == MODEL_TABLES
    assert set(_query(empty_database_url, _KEY_CONSTRAINT_NAMES)) == expected_names


def test_migrated_schema_has_no_drift_from_the_models(empty_database_url: str) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "head")
    _query(empty_database_url, "CREATE EXTENSION postgis_topology")

    command.check(config)


def test_downgrade_to_base_removes_the_template_tables_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, BEFORE_USERS_RETIREMENT)

    command.downgrade(config, "base")

    assert (MIGRATED_TABLES | RETIRED_TEMPLATE_USERS_TABLES).isdisjoint(
        _query(empty_database_url, _PUBLIC_TABLES)
    )
    assert _query(empty_database_url, _PROCRASTINATE_ROUTINES_AND_TYPES) == []
    assert _query(empty_database_url, _APPLIED_REVISIONS) == []

    command.upgrade(config, "head")

    assert MIGRATED_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))


def test_audits_downgrade_drops_tables_and_trigger_functions_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0023_audits_schema")

    command.downgrade(config, "0013_users_template_retirement")

    assert AUDITS_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))
    assert (
        _query(empty_database_url, "SELECT proname FROM pg_proc WHERE proname LIKE 'audit\\_%'")
        == []
    )

    command.upgrade(config, "head")

    assert AUDITS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))


def test_reports_downgrade_drops_tables_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0024_reports_schema")

    command.downgrade(config, "0023_audits_schema")

    assert REPORTS_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))

    command.upgrade(config, "head")

    assert REPORTS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))


def test_events_downgrade_drops_the_five_tables_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0025_events_schema")
    assert EVENTS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))

    command.downgrade(config, "0024_reports_schema")

    assert EVENTS_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))

    command.upgrade(config, "head")

    assert EVENTS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))


def test_blocks_downgrade_drops_the_table_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0029_blocks_schema")
    assert BLOCKS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))

    command.downgrade(config, "0028_places_schema")

    assert BLOCKS_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))

    command.upgrade(config, "head")

    assert BLOCKS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))


def test_places_downgrade_drops_the_four_tables_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0028_places_schema")
    assert PLACES_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))

    command.downgrade(config, "0027_users_data_subject_requests")

    assert PLACES_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))

    command.upgrade(config, "head")

    assert PLACES_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))


def test_invitations_downgrade_drops_the_four_tables_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0026_invitations_schema")
    assert INVITATIONS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))

    command.downgrade(config, "0025_events_schema")

    assert INVITATIONS_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))

    command.upgrade(config, "head")

    assert INVITATIONS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))


def test_requests_downgrade_drops_the_two_tables_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0030_requests_schema")
    assert REQUESTS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))

    command.downgrade(config, "0029_blocks_schema")

    assert REQUESTS_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))

    command.upgrade(config, "head")

    assert REQUESTS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))


def test_chats_downgrade_drops_the_three_tables_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0031_chats_schema")
    assert CHATS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))

    command.downgrade(config, "0030_requests_schema")

    assert CHATS_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))

    command.upgrade(config, "head")

    assert CHATS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))


def test_participations_downgrade_drops_the_seven_tables_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0032_participations_schema")
    assert PARTICIPATIONS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))

    command.downgrade(config, "0031_chats_schema")

    assert PARTICIPATIONS_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))

    command.upgrade(config, "head")

    assert PARTICIPATIONS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))


def test_attendances_downgrade_drops_the_three_tables_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0034_attendances_schema")
    assert ATTENDANCES_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))

    command.downgrade(config, "0033_reports_reply_seed")

    assert ATTENDANCES_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))

    command.upgrade(config, "head")

    assert ATTENDANCES_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))


def test_notifications_downgrade_drops_the_eight_tables_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0035_notifications_schema")
    assert NOTIFICATIONS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))

    command.downgrade(config, "0034_attendances_schema")

    assert NOTIFICATIONS_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))

    command.upgrade(config, "head")

    assert NOTIFICATIONS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))


def test_analytics_downgrade_drops_the_seven_tables_and_seeds_the_state_row_again(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0036_analytics_schema")
    assert ANALYTICS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))
    assert _query(empty_database_url, "SELECT id FROM analytics_metrics_state") == [1]

    command.downgrade(config, "0035_notifications_schema")

    assert ANALYTICS_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))

    command.upgrade(config, "head")

    assert _query(empty_database_url, "SELECT id FROM analytics_metrics_state") == [1]


def test_integration_database_is_migrated_to_head_without_drift(
    integration_settings: Any,
) -> None:
    command.check(alembic_config())

    assert _query(integration_settings.database_url_async, _APPLIED_REVISIONS) == [_head_revision()]


def test_application_starts_on_an_unmigrated_database_without_issuing_ddl(
    empty_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import get_settings
    from app.main import create_app
    from tests.integration_helpers import stub_storage_without_s3_store

    with monkeypatch.context() as patched_environment:
        patched_environment.setenv("DATABASE_URL", empty_database_url)
        get_settings.cache_clear()
        try:
            application = create_app()
            with TestClient(application) as client:
                stub_storage_without_s3_store(application)
                liveness = client.get("/health")
                readiness = client.get("/health/ready")
        finally:
            get_settings.cache_clear()

    assert liveness.status_code == 200
    assert readiness.status_code == 200
    assert _query(empty_database_url, _PUBLIC_TABLES) == []


def test_plans_downgrade_drops_the_two_tables_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0038_plans_schema")
    assert PLANS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))

    command.downgrade(config, "0037_event_photo_alt_optional")

    assert PLANS_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))

    command.upgrade(config, "head")

    assert PLANS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))


def test_incidents_downgrade_drops_the_tables_and_triggers_and_allows_a_new_upgrade(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, "0039_incidents_schema")
    assert INCIDENTS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))

    command.downgrade(config, "0038_plans_schema")

    assert INCIDENTS_TABLES.isdisjoint(_query(empty_database_url, _PUBLIC_TABLES))
    assert (
        _query(
            empty_database_url,
            "SELECT proname FROM pg_proc WHERE proname LIKE 'incident%'",
        )
        == []
    )

    command.upgrade(config, "head")

    assert INCIDENTS_TABLES <= set(_query(empty_database_url, _PUBLIC_TABLES))
