import asyncio
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta, timezone
from importlib.metadata import version
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
import yaml
from procrastinate.jobs import Job
from procrastinate.schema import SchemaManager
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import DomainEvent, EventDefinition, EventEnvelope
from app.common.events.jobs import (
    JobDefinition,
    JobRequest,
    job_request_name,
    requested_job_name,
)
from app.common.events.json_safe import InvalidPayloadError, to_json_safe
from app.common.events.outbox import InvalidJobRequestError, UnregisteredEventError
from app.common.events.registry import (
    EventRegistry,
    JobRegistry,
    RegistryError,
    SubscriberRegistry,
)
from app.common.events.subscriber import Subscriber
from app.core.jobs import BackoffRetryStrategy, delivery_lock, delivery_queueing_lock
from app.core.outbox.dead_letters import describe_error
from app.core.outbox.delivery import (
    MAX_ATTEMPTS,
    RETRY_MAX_SECONDS,
    is_last_attempt,
    retry_delay_seconds,
)
from app.core.outbox.plan import (
    DeadLetter,
    DeferJob,
    DeliverEvent,
    OutboxRow,
    decide,
)
from app.core.outbox.store import OutboxStore, aggregate_lock_key
from migrations.third_party import (
    PROCRASTINATE_SCHEMA_SQL,
    PROCRASTINATE_VERSION,
    SqlScriptError,
    procrastinate_schema_statements,
    split_sql_statements,
)

ROOT = Path(__file__).resolve().parents[2]
NOTE_CREATED = "tests.note.created"
EVENTS = EventRegistry.build({"tests": [EventDefinition(NOTE_CREATED)]})


class _Listener(Subscriber):
    def __init__(self, name: Any, event_name: Any = NOTE_CREATED, event_version: Any = 1) -> None:
        self.name = name
        self.event_name = event_name
        self.event_version = event_version
        self.handled: list[UUID] = []

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        self.handled.append(event.outbox_id)


async def _no_op(_session: AsyncSession, _args: Any) -> None:
    return None


class _UntouchableSession:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"the store reached the database through {name}")


class _Inbox:
    def __init__(self, known: set[tuple[str, UUID]]) -> None:
        self.known = known

    async def record(self, subscriber: str, outbox_id: UUID) -> bool:
        if (subscriber, outbox_id) in self.known:
            return False
        self.known.add((subscriber, outbox_id))
        return True


def _row(
    *,
    name: str = NOTE_CREATED,
    version: int = 1,
    aggregate_id: UUID | None = None,
    aggregate_seq: int = 1,
) -> OutboxRow:
    return OutboxRow(
        outbox_id=uuid4(),
        name=name,
        version=version,
        aggregate_type="note",
        aggregate_id=aggregate_id or uuid4(),
        aggregate_seq=aggregate_seq,
        payload={},
        schedule_at=None,
        queueing_lock=None,
    )


def _envelope() -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name=NOTE_CREATED,
        version=1,
        occurred_at=datetime.now(UTC),
        aggregate_type="note",
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload={},
    )


# Registries


def test_event_registry_knows_declared_names_and_versions() -> None:
    registry = EventRegistry.build(
        {"tests": [EventDefinition(NOTE_CREATED), EventDefinition(NOTE_CREATED, version=2)]}
    )

    assert registry.has(NOTE_CREATED, 1)
    assert registry.has(NOTE_CREATED, 2)
    assert not registry.has(NOTE_CREATED, 3)
    assert not registry.has("tests.note.changed", 1)


@pytest.mark.parametrize(
    ("module_events", "message"),
    [
        ({"tests": [EventDefinition("")]}, "event '' of module tests is not named"),
        ({"tests": [EventDefinition("tests.note")]}, "is not named <module>.<entity>.<past_verb>"),
        ({"tests": [EventDefinition("Tests.Note.Created")]}, "is not named"),
        (
            {"users": [EventDefinition(NOTE_CREATED)]},
            "event tests.note.created is declared by module users",
        ),
        (
            {"tests": [EventDefinition(NOTE_CREATED, version=0)]},
            "event tests.note.created has version 0",
        ),
        (
            {"tests": [EventDefinition(NOTE_CREATED), EventDefinition(NOTE_CREATED)]},
            "event tests.note.created v1 is declared twice",
        ),
    ],
)
def test_event_registry_rejects_defects(
    module_events: dict[str, list[EventDefinition]],
    message: str,
) -> None:
    with pytest.raises(RegistryError, match=message):
        EventRegistry.build(module_events)


def test_subscriber_registry_maps_events_to_their_subscribers() -> None:
    first = _Listener("tests.first")
    second = _Listener("tests.second")

    registry = SubscriberRegistry.build([first, second], EVENTS)

    assert registry.for_event(NOTE_CREATED, 1) == (first, second)
    assert registry.for_event(NOTE_CREATED, 2) == ()
    assert registry.get("tests.second") is second
    assert registry.get("tests.third") is None


@pytest.mark.parametrize(
    ("subscribers", "message"),
    [
        (
            [_Listener("tests.first"), _Listener("tests.first")],
            "subscriber tests.first is registered twice",
        ),
        (
            [_Listener("tests.first", event_name="tests.note.removed")],
            "subscriber tests.first listens to the unknown event 'tests.note.removed' v1",
        ),
        (
            [_Listener("tests.first", event_version=2)],
            "subscriber tests.first listens to the unknown event 'tests.note.created' v2",
        ),
        ([_Listener("tests:first")], "subscriber 'tests:first' .* is not named"),
        ([_Listener(None)], "subscriber None .* is not named"),
    ],
)
def test_subscriber_registry_rejects_defects(subscribers: list[Subscriber], message: str) -> None:
    with pytest.raises(RegistryError, match=message):
        SubscriberRegistry.build(subscribers, EVENTS)


def test_job_registry_rejects_a_duplicate_and_a_malformed_name() -> None:
    job = JobDefinition(name="tests.record", handler=_no_op)

    assert JobRegistry.build([job]).names == ("tests.record",)
    with pytest.raises(RegistryError, match="job tests.record is declared twice"):
        JobRegistry.build([job, JobDefinition(name="tests.record", handler=_no_op)])
    with pytest.raises(RegistryError, match="job 'record' is not named <module>.<job>"):
        JobRegistry.build([JobDefinition(name="record", handler=_no_op)])


def test_composition_root_registries_are_valid_and_ship_no_demo() -> None:
    from app.core.dependencies import build_event_registry, build_subscriber_registry
    from app.worker import JOBS, build_job_registry

    events = build_event_registry()

    assert events.definitions == frozenset(
        {
            EventDefinition("audits.emergency_action.recorded"),
            EventDefinition("auth.session.created"),
            EventDefinition("auth.session.revoked"),
            EventDefinition("auth.phone.verified"),
            EventDefinition("auth.identity.linked"),
            EventDefinition("auth.staff.signed_in"),
            EventDefinition("auth.staff.locked"),
            EventDefinition("users.user.deleted", 2),
            EventDefinition("users.user.status_changed", 2),
            EventDefinition("users.user.merged"),
            EventDefinition("users.user.registered"),
            EventDefinition("users.consent.changed"),
            EventDefinition("users.age_review.queued"),
            EventDefinition("users.user.commercial_changed"),
            EventDefinition("users.user.deletion_requested"),
            EventDefinition("users.export.requested"),
            EventDefinition("users.export.ready"),
            EventDefinition("users.export.expired"),
            # Emitted by legal_documents, consumed by users.
            EventDefinition("legal_documents.document.took_effect"),
            # Emitted by legal_documents on announce; informational (no subscriber).
            EventDefinition("legal_documents.document.published"),
            EventDefinition("reports.case.created"),
            EventDefinition("reports.case.status_changed"),
            EventDefinition("reports.moderation_action.applied", 3),
            EventDefinition("reports.moderation_action.reverted", 2),
            EventDefinition("reports.moderation_action.ended", 2),
            EventDefinition("reports.moderation_action.finalized"),
            EventDefinition("reports.automated_decision.applied"),
            EventDefinition("reports.automated_decision.lifted", 2),
            EventDefinition("reports.age_check.expired"),
            EventDefinition("reports.age_check.confirmed"),
            EventDefinition("reports.stop_word.changed"),
            EventDefinition("reports.case.purged"),
            # Emitted by events (`data_purged` is reserved, never emitted).
            EventDefinition("events.event.published", 2),
            EventDefinition("events.event.review_requested", 2),
            EventDefinition("events.event.review_declined"),
            EventDefinition("events.event.changed", 2),
            EventDefinition("events.event.hidden", 2),
            EventDefinition("events.event.unpublished", 2),
            EventDefinition("events.event.cancelled", 2),
            EventDefinition("events.event.started"),
            EventDefinition("events.event.completed"),
            EventDefinition("events.event.deleted"),
            EventDefinition("events.event.place_hours_conflict_detected"),
            EventDefinition("events.event.photo_removed"),
            EventDefinition("events.event.data_purged"),
            EventDefinition("events.moderation_action.rejected"),
            # Emitted by invitations.
            EventDefinition("invitations.invitation.sent"),
            EventDefinition("invitations.sender_restriction.applied"),
            EventDefinition("invitations.sender_restriction.lifted", 2),
            # Emitted by attendances.
            EventDefinition("attendances.record.created"),
            EventDefinition("attendances.record.removed"),
            EventDefinition("attendances.recording.corrected"),
            EventDefinition("attendances.event.evaluated"),
            # Emitted by participations.
            EventDefinition("participations.join_request.created"),
            EventDefinition("participations.join_request.approved", 2),
            EventDefinition("participations.join_request.declined"),
            EventDefinition("participations.join_request.cancelled"),
            EventDefinition("participations.join_request.expired"),
            EventDefinition("participations.participation.joined"),
            EventDefinition("participations.participation.ended"),
            EventDefinition("participations.waitlist.joined"),
            EventDefinition("participations.waitlist.left"),
            EventDefinition("participations.waitlist.promoted", 2),
            EventDefinition("participations.waitlist.closed", 2),
            EventDefinition("participations.confirmation.confirmed"),
            EventDefinition("participations.confirmation.reset"),
            EventDefinition("participations.restriction.applied", 2),
            EventDefinition("participations.restriction.lifted", 2),
            EventDefinition("participations.event.start_snapshotted"),
            # Emitted by media.
            EventDefinition("media.media.rejected"),
            # Emitted by blocks.
            EventDefinition("blocks.block.created"),
            EventDefinition("blocks.block.removed"),
            # Consumed by notifications until the owner epics (epic 20, story 1).
            EventDefinition("chats.chat.created"),
            EventDefinition("chats.message.sent"),
            EventDefinition("chats.read_marker.moved"),
            EventDefinition("chats.chat.read_only"),
            EventDefinition("chats.message.removed"),
            # Emitted by incidents (story 23-2).
            EventDefinition("incidents.incident.registered"),
            # Emitted by incidents (story 23-6).
            EventDefinition("incidents.incident.closed"),
            # Emitted by plans (story 18-6).
            EventDefinition("plans.reminder.due"),
            # Consumed-event placeholders until the owner epics (events story 14-2).
            EventDefinition("places.place.updated"),
            EventDefinition("places.place.archived"),
            # Emitted by media.
            EventDefinition("media.media.hidden"),
            EventDefinition("media.media.restored"),
            # Consumed by media until the users admin stories (epic 13).
            EventDefinition("users.legal_hold.released"),
        }
    )
    subscribers = build_subscriber_registry(events)
    assert set(subscribers.by_name) == {
        "audits.record_staff_lockout",
        "audits.record_staff_sign_in",
        "audits.record_system_moderation_action",
        "chats.apply_message_moderation",
        "chats.cancel_on_event_cancelled",
        "chats.create_on_event_published",
        "chats.delete_on_event_data_purged",
        "chats.freeze_on_event_hidden",
        "chats.freeze_on_event_unpublished",
        "chats.revert_message_moderation",
        "chats.update_end_on_event_changed",
        "chats.erase_on_user_deleted",
        "chats.release_on_legal_hold_released",
        "chats.revoke_membership_on_participation_ended",
        "chats.publish_unread_on_participation_joined",
        "chats.close_sockets_on_status_changed",
        "chats.close_sockets_on_user_deleted",
        "chats.publish_unread_on_block_created",
        "chats.publish_unread_on_block_removed",
        "invitations.accept_on_join",
        "invitations.cooldown_on_automated_decision_applied",
        "invitations.cooldown_on_automated_decision_lifted",
        "invitations.cooldown_on_moderation_action_applied",
        "invitations.cooldown_on_moderation_action_ended",
        "invitations.cooldown_on_moderation_action_reverted",
        "invitations.erase_on_legal_hold_released",
        "invitations.erase_on_user_deleted",
        "invitations.expire_link_on_cancelled",
        "invitations.mark_reported_on_case_created",
        "invitations.withhold_on_block_created",
        "invitations.request_link_expiry_on_changed",
        "invitations.request_link_expiry_on_published",
        "analytics.apply_start_snapshot",
        "analytics.drop_metrics_on_cancelled",
        "analytics.upsert_metrics_on_corrected",
        "analytics.upsert_metrics_on_evaluated",
        "participations.close_on_cancelled",
        "participations.reliability_samples_on_corrected",
        "participations.reliability_samples_on_evaluated",
        "participations.reset_confirmations_on_changed",
        "participations.restriction_on_automated_decision_applied",
        "participations.restriction_on_automated_decision_lifted",
        "participations.restriction_on_moderation_action_applied",
        "participations.restriction_on_moderation_action_ended",
        "participations.restriction_on_moderation_action_reverted",
        "participations.withdraw_banned_user",
        "participations.withdraw_blocked_user",
        "participations.withdraw_deleted_user",
        "auth.erase_deleted_user",
        "attendances.upsert_state_on_published",
        "attendances.refresh_state_on_changed",
        "attendances.cancel_on_event_cancelled",
        "reports.apply_event_hidden",
        "reports.apply_event_moderation_rejected",
        "reports.apply_event_published",
        "reports.apply_event_review_requested",
        "reports.apply_event_unpublished",
        "reports.reattribute_merged_cases",
        "blocks.move_merged_blocks",
        "blocks.remove_user_blocks",
        "events.apply_moderation_action",
        "events.revert_moderation_action",
        "events.apply_owner_status",
        "events.cancel_events_of_deleted_user",
        "events.count_leave_after_change",
        "events.apply_media_rejected",
        "events.apply_media_hidden",
        "events.recheck_place_hours",
        "reports.reload_stop_words",
        "requests.erase_on_user_deleted",
        "requests.erase_on_user_merged",
        "requests.note_automated_decision_lifted",
        "requests.project_case_created",
        "requests.project_case_status_changed",
        "requests.project_export_expired",
        "requests.project_export_ready",
        "requests.project_export_requested",
        "requests.project_join_request_approved",
        "requests.project_join_request_cancelled",
        "requests.project_join_request_created",
        "requests.project_join_request_declined",
        "requests.project_join_request_expired",
        "requests.project_moderation_action_applied",
        "requests.project_moderation_action_reverted",
        "requests.project_waitlist_closed",
        "requests.project_waitlist_promoted",
        "media.erase_user_media",
        "media.hide_on_moderation",
        "media.purge_released_hold",
        "media.release_case_media",
        "media.remove_on_finalize",
        "media.restore_on_revert",
        "users.apply_moderation_hold",
        "users.delete_on_age_check_confirmed",
        "users.delete_on_age_check_expired",
        "users.release_ended_hold",
        "users.release_reverted_hold",
        "users.reset_marketing_consents",
        "plans.organizer_item_on_event_published",
        "plans.organizer_item_on_event_review_requested",
        "plans.organizer_item_on_event_review_declined",
        "plans.delete_organizer_item_on_event_deleted",
        "plans.refresh_item_times_on_event_changed",
        "plans.mark_items_cancelled_on_event_cancelled",
        "plans.erase_items_on_user_deleted",
        "plans.participant_item_on_join_request_created",
        "plans.participant_item_on_join_request_approved",
        "plans.participant_item_on_join_request_declined",
        "plans.participant_item_on_join_request_cancelled",
        "plans.participant_item_on_join_request_expired",
        "plans.participant_item_on_participation_joined",
        "plans.participant_item_on_participation_ended",
        "plans.participant_item_on_waitlist_joined",
        "plans.participant_item_on_waitlist_left",
        "plans.participant_item_on_waitlist_closed",
        "plans.schedule_reminders_on_participation_joined",
        "plans.cancel_reminders_on_participation_ended",
        "plans.reschedule_reminders_on_event_changed",
        "plans.reschedule_reminders_on_event_resumed",
        "plans.cancel_reminders_on_event_cancelled",
        "plans.erase_reminders_on_user_deleted",
        "analytics.count_attend_on_record_created",
        "analytics.count_attend_on_record_removed",
        "notifications.notify_new_sign_in",
        "notifications.apply_session_revoked",
        "notifications.notify_deletion_confirmed",
        "notifications.erase_on_user_deleted",
        "notifications.erase_on_user_merged",
        "notifications.drop_marketing_on_consent_withdrawn",
        "notifications.notify_export_ready",
        "notifications.notify_export_expired",
        "notifications.alert_staff_locked",
        "notifications.alert_age_review_queued",
        "notifications.alert_incident_registered",
        "notifications.alert_emergency_activity",
        "notifications.notify_invitation",
        "notifications.notify_chat_message",
        "notifications.mark_chat_read",
        "notifications.notify_plan_reminder",
        "notifications.notify_case_received",
        "notifications.notify_case_status",
        "notifications.notify_moderation_decision",
        "notifications.notify_moderation_reverted",
        "notifications.notify_automated_decision_applied",
        "notifications.notify_automated_decision_lifted",
        "notifications.remove_staff_push_token_on_session_revoked",
        "notifications.remove_staff_push_tokens_on_user_deleted",
        "notifications.notify_event_published",
        "notifications.arm_check_off_on_published",
        "notifications.notify_event_review_requested",
        "notifications.notify_event_review_declined",
        "notifications.notify_event_changed",
        "notifications.arm_check_off_on_changed",
        "notifications.notify_event_hidden",
        "notifications.notify_event_unpublished",
        "notifications.notify_event_cancelled",
        "notifications.cancel_check_off_on_cancelled",
        "notifications.notify_place_hours_conflict",
        "notifications.notify_event_photo_removed",
        "notifications.notify_join_request_created",
        "notifications.notify_join_request_approved",
        "notifications.notify_join_request_declined",
        "notifications.notify_waitlist_promoted",
        "notifications.notify_seat_released",
        "notifications.notify_no_seat_at_start",
    }
    assert [item.name for item in subscribers.for_event("users.user.deleted", 2)] == [
        "auth.erase_deleted_user",
        "media.erase_user_media",
        "invitations.erase_on_user_deleted",
        "requests.erase_on_user_deleted",
        "blocks.remove_user_blocks",
        "notifications.erase_on_user_deleted",
        "notifications.remove_staff_push_tokens_on_user_deleted",
        "plans.erase_items_on_user_deleted",
        "plans.erase_reminders_on_user_deleted",
        "chats.erase_on_user_deleted",
        "chats.close_sockets_on_user_deleted",
    ]
    assert [
        item.name for item in subscribers.for_event("legal_documents.document.took_effect", 1)
    ] == ["users.reset_marketing_consents"]
    assert build_job_registry().names == (
        "analytics.count_kz_users",
        "analytics.recalculate_metrics",
        "attendances.create_author_record",
        "attendances.evaluate_recording",
        "attendances.sweep",
        "audits.purge_access_log",
        "audits.verify_chain",
        "auth.expire_staff_setup_tokens",
        "auth.purge_activity_days",
        "auth.purge_expired_sessions",
        "chats.close_chats",
        "events.auto_approve_overdue_reviews",
        "events.complete_finished",
        "events.emit_started",
        "incidents.erase_notice_recipients",
        "incidents.flag_deadlines",
        "invitations.expire_links_at_start",
        "legal_documents.activate_due_versions",
        "media.purge_abandoned_uploads",
        "media.purge_orphans",
        "media.purge_removed",
        "media.restrict_file",
        "notifications.deliver_incident_notice_batch",
        "notifications.dispatch",
        "notifications.fire_check_off_reminders",
        "notifications.purge_expired",
        "notifications.purge_stale_staff_push_tokens",
        "notifications.release_quiet_hours",
        "notifications.retry_deliveries",
        "notifications.send_marketing_recommendations",
        "notifications.send_staff_alert_email",
        "notifications.send_staff_web_push",
        "participations.process_event_start",
        "participations.promote_waitlist",
        "participations.recalculate_reliability",
        "participations.sweep_event_starts",
        "plans.send_reminder",
        "plans.sweep_reminders",
        "platform.purge_idempotency_keys",
        "reports.close_answered_cases",
        "reports.dispatch_moderation_actions",
        "reports.expire_automated_decisions",
        "reports.finalize_photo_decisions",
        "reports.flag_case_deadlines",
        "reports.purge_retained_cases",
        "requests.purge_completed",
        "users.build_data_export",
        "users.expire_data_exports",
        "users.expire_identity_flags",
        "users.process_account_deletions",
        "users.release_held_scopes",
    )
    assert [job.name for job in JOBS] == [
        "platform.purge_idempotency_keys",
        "auth.purge_activity_days",
        "invitations.expire_links_at_start",
        "auth.purge_expired_sessions",
        "requests.purge_completed",
        "legal_documents.activate_due_versions",
        "auth.expire_staff_setup_tokens",
        "users.expire_identity_flags",
        "users.process_account_deletions",
        "users.release_held_scopes",
        "users.build_data_export",
        "media.purge_abandoned_uploads",
        "media.purge_orphans",
        "media.purge_removed",
        "media.restrict_file",
        "users.expire_data_exports",
        "reports.close_answered_cases",
        "reports.dispatch_moderation_actions",
        "reports.flag_case_deadlines",
        "reports.purge_retained_cases",
        "reports.finalize_photo_decisions",
        "reports.expire_automated_decisions",
        "audits.purge_access_log",
        "audits.verify_chain",
        "events.auto_approve_overdue_reviews",
        "events.emit_started",
        "events.complete_finished",
        "participations.promote_waitlist",
        "participations.process_event_start",
        "participations.sweep_event_starts",
        "participations.recalculate_reliability",
        "notifications.dispatch",
        "notifications.retry_deliveries",
        "notifications.release_quiet_hours",
        "notifications.fire_check_off_reminders",
        "notifications.send_marketing_recommendations",
        "notifications.purge_expired",
        "notifications.purge_stale_staff_push_tokens",
        "notifications.send_staff_alert_email",
        "notifications.deliver_incident_notice_batch",
        "notifications.send_staff_web_push",
        "attendances.create_author_record",
        "attendances.evaluate_recording",
        "attendances.sweep",
        "chats.close_chats",
        "plans.send_reminder",
        "plans.sweep_reminders",
        "analytics.count_kz_users",
        "analytics.recalculate_metrics",
        "incidents.flag_deadlines",
        "incidents.erase_notice_recipients",
    ]


def test_api_and_worker_refuse_to_start_with_a_subscriber_for_an_unknown_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core import dependencies
    from app.core.config import get_settings
    from app.main import create_app
    from app.worker import build_runtime

    monkeypatch.setattr(
        dependencies,
        "build_subscribers",
        lambda: (_Listener("tests.first"),),
    )

    with pytest.raises(RegistryError, match="subscriber tests.first listens to the unknown event"):
        create_app()
    with pytest.raises(RegistryError, match="subscriber tests.first listens to the unknown event"):
        build_runtime(get_settings())


def test_api_and_worker_refuse_to_start_with_a_duplicate_subscriber(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core import dependencies
    from app.core.config import get_settings
    from app.main import create_app
    from app.worker import build_runtime

    monkeypatch.setattr(dependencies, "MODULE_EVENTS", {"tests": (EventDefinition(NOTE_CREATED),)})
    monkeypatch.setattr(
        dependencies,
        "build_subscribers",
        lambda: (_Listener("tests.first"), _Listener("tests.first")),
    )

    with pytest.raises(RegistryError, match="subscriber tests.first is registered twice"):
        create_app()
    with pytest.raises(RegistryError, match="subscriber tests.first is registered twice"):
        build_runtime(get_settings())


def test_worker_refuses_to_start_with_a_job_declared_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import worker
    from app.core.config import get_settings

    job = JobDefinition(name="tests.record", handler=_no_op)
    monkeypatch.setattr(worker, "JOBS", (job, job))

    with pytest.raises(RegistryError, match="job tests.record is declared twice"):
        worker.build_runtime(get_settings())


# Subscriber base


def test_subscriber_runs_its_effect_once_per_inbox_key() -> None:
    listener = _Listener("tests.first")
    inbox = _Inbox(set())
    event = _envelope()
    session: Any = object()

    async def scenario() -> list[bool]:
        return [
            await listener.deliver(event, session, inbox),
            await listener.deliver(event, session, inbox),
        ]

    assert asyncio.run(scenario()) == [True, False]
    assert listener.handled == [event.outbox_id]
    assert inbox.known == {("tests.first", event.outbox_id)}


# Store


def test_store_rejects_an_unregistered_event_before_touching_the_database() -> None:
    session: Any = _UntouchableSession()
    store = OutboxStore(session, EVENTS)

    with pytest.raises(UnregisteredEventError, match="tests.note.removed v1"):
        asyncio.run(store.emit(DomainEvent(name="tests.note.removed", aggregate_id=uuid4())))
    with pytest.raises(UnregisteredEventError, match="tests.note.created v2"):
        asyncio.run(store.emit(DomainEvent(name=NOTE_CREATED, aggregate_id=uuid4(), version=2)))


@pytest.mark.parametrize(
    ("request_", "message"),
    [
        (JobRequest(job_name="record"), "is not named <module>.<job>"),
        (JobRequest(job_name="job:tests.record"), "is not named <module>.<job>"),
        (
            JobRequest(job_name="tests.record", schedule_at=datetime(2030, 1, 1)),
            "schedule_at without a time zone",
        ),
        (JobRequest(job_name="tests.record", queueing_lock=""), "empty queueing_lock"),
        (
            JobRequest(job_name="tests.record", args={"timestamp": 1}),
            "reserved args key 'timestamp'",
        ),
        (
            JobRequest(job_name="tests.record", args={"outbox_id": "x"}),
            "reserved args key 'outbox_id'",
        ),
        (JobRequest(job_name="tests.record", args={"note-id": 1}), "is not an identifier"),
        (JobRequest(job_name="tests.record", args={"": 1}), "is not an identifier"),
    ],
)
def test_store_rejects_a_malformed_job_request_before_touching_the_database(
    request_: JobRequest,
    message: str,
) -> None:
    session: Any = _UntouchableSession()

    with pytest.raises(InvalidJobRequestError, match=message):
        asyncio.run(OutboxStore(session, EVENTS).request_job(request_))


def test_payload_values_become_json_text_for_ids_and_times() -> None:
    note_id = uuid4()

    converted = to_json_safe(
        {
            "id": note_id,
            "at": datetime(2026, 11, 24, 18, 30, tzinfo=timezone(timedelta(hours=5))),
            "on": date(2026, 12, 1),
            "items": (1, 2.5, None, True, "text"),
            "nested": {"ids": [note_id]},
        },
        "payload",
    )

    assert converted == {
        "id": str(note_id),
        "at": "2026-11-24T13:30:00+00:00",
        "on": "2026-12-01",
        "items": [1, 2.5, None, True, "text"],
        "nested": {"ids": [str(note_id)]},
    }


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({"raw": b"bytes"}, "payload.raw has the type bytes"),
        ({"items": [{"at": datetime(2026, 1, 1)}]}, r"payload.items\[0\].at is a datetime without"),
        ({"ratio": float("nan")}, "payload.ratio is not a finite number"),
        ({1: "x"}, "payload has the non-text key 1"),
        ({"tags": {"a", "b"}}, "payload.tags has the type set"),
    ],
)
def test_payload_values_json_cannot_hold_are_refused_by_position(value: Any, message: str) -> None:
    with pytest.raises(InvalidPayloadError, match=message):
        to_json_safe(value, "payload")


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({"note": "a\x00b"}, "payload.note holds a NUL character"),
        ({"items": ["\ud800"]}, r"payload.items\[0\] holds text that is not valid Unicode"),
        ({"a\x00b": 1}, "payload key 'a\\\\x00b' holds a NUL character"),
        ({"nested": {"\udfff": 1}}, "payload.nested key .* holds text that is not valid Unicode"),
    ],
)
def test_payload_text_jsonb_cannot_store_is_refused_by_position(value: Any, message: str) -> None:
    with pytest.raises(InvalidPayloadError, match=message):
        to_json_safe(value, "payload")


def test_store_rejects_an_unsafe_payload_before_touching_the_database() -> None:
    session: Any = _UntouchableSession()

    with pytest.raises(InvalidPayloadError, match="payload of tests.note.created.raw"):
        asyncio.run(
            OutboxStore(session, EVENTS).emit(
                DomainEvent(name=NOTE_CREATED, aggregate_id=uuid4(), payload={"raw": object()})
            )
        )


def test_event_aggregate_type_is_the_entity_segment_and_lock_keys_differ_per_aggregate() -> None:
    aggregate_id = uuid4()

    assert DomainEvent(name="events.event.cancelled", aggregate_id=aggregate_id).aggregate_type == (
        "event"
    )
    assert aggregate_lock_key("event", aggregate_id) != aggregate_lock_key("note", aggregate_id)
    assert aggregate_lock_key("event", aggregate_id) != aggregate_lock_key("event", uuid4())


def test_job_request_names_round_trip() -> None:
    assert job_request_name("platform.purge_idempotency_keys") == (
        "job:platform.purge_idempotency_keys"
    )
    assert requested_job_name("job:platform.purge_idempotency_keys") == (
        "platform.purge_idempotency_keys"
    )
    assert requested_job_name(NOTE_CREATED) is None


# Dispatcher decisions


def test_dispatcher_defers_one_delivery_per_subscriber_of_the_event() -> None:
    subscribers = SubscriberRegistry.build(
        [_Listener("tests.first"), _Listener("tests.second")], EVENTS
    )

    decision = decide(_row(), EVENTS, subscribers, JobRegistry.build([]))

    assert decision == DeliverEvent(("tests.first", "tests.second"))


def test_dispatcher_marks_an_event_nobody_listens_to_as_dispatched() -> None:
    decision = decide(_row(), EVENTS, SubscriberRegistry.build([], EVENTS), JobRegistry.build([]))

    assert decision == DeliverEvent(())


def test_dispatcher_dead_letters_an_unregistered_event_name_or_version() -> None:
    subscribers = SubscriberRegistry.build([_Listener("tests.first")], EVENTS)
    jobs = JobRegistry.build([])

    assert decide(_row(name="tests.note.removed"), EVENTS, subscribers, jobs) == DeadLetter(
        "event tests.note.removed v1 is not registered"
    )
    assert decide(_row(version=2), EVENTS, subscribers, jobs) == DeadLetter(
        "event tests.note.created v2 is not registered"
    )


def test_dispatcher_defers_a_registered_job_and_dead_letters_an_unknown_one() -> None:
    subscribers = SubscriberRegistry.build([], EVENTS)
    jobs = JobRegistry.build([JobDefinition(name="tests.record", handler=_no_op)])

    assert decide(_row(name="job:tests.record"), EVENTS, subscribers, jobs) == DeferJob(
        "tests.record"
    )
    assert decide(_row(name="job:tests.unknown"), EVENTS, subscribers, jobs) == DeadLetter(
        "job tests.unknown is not registered"
    )


# Retry and dead-letter policy


def test_retry_delay_doubles_from_the_base_up_to_the_cap() -> None:
    delays = [
        retry_delay_seconds(attempts, base_seconds=2, max_seconds=100) for attempts in range(8)
    ]

    assert delays == [2, 4, 8, 16, 32, 64, 100, 100]


def test_tenth_attempt_is_the_last_one() -> None:
    assert MAX_ATTEMPTS == 10
    assert [is_last_attempt(previous) for previous in (0, 8, 9, 10)] == [False, False, True, True]


def test_retry_delay_reaches_its_default_cap_and_survives_huge_attempt_counts() -> None:
    assert retry_delay_seconds(8) == RETRY_MAX_SECONDS
    assert retry_delay_seconds(10**9, base_seconds=2, max_seconds=100) == 100
    assert retry_delay_seconds(10**9, base_seconds=0.5, max_seconds=float("inf")) == 0.5 * 2**30


def _job(attempts: int) -> Job:
    return Job(
        id=1,
        queue="outbox",
        lock=None,
        queueing_lock=None,
        task_name="platform.deliver_event",
        attempts=attempts,
    )


def test_retry_strategy_schedules_every_failed_attempt_with_backoff() -> None:
    strategy = BackoffRetryStrategy(base_seconds=2, max_seconds=100)

    def delay_after(attempts: int) -> float:
        before = datetime.now(UTC)
        decision = strategy.get_retry_decision(exception=RuntimeError(), job=_job(attempts))
        assert decision is not None and decision.retry_at is not None
        return (decision.retry_at - before) / timedelta(seconds=1)

    assert delay_after(0) == pytest.approx(2, abs=0.5)
    assert delay_after(3) == pytest.approx(16, abs=0.5)
    assert delay_after(30) == pytest.approx(100, abs=0.5)


def test_retry_strategy_with_a_limit_stops_after_the_last_attempt() -> None:
    strategy = BackoffRetryStrategy(base_seconds=2, max_seconds=100, max_attempts=3)

    decisions = [
        strategy.get_retry_decision(exception=RuntimeError(), job=_job(attempts))
        for attempts in (0, 1, 2, 3)
    ]

    assert [decision is not None for decision in decisions] == [True, True, False, False]


def test_dead_letter_reason_names_the_error_type_without_its_text() -> None:
    reason = describe_error(ValueError("synthetic-secret-value"))

    assert reason == "builtins.ValueError"


def test_delivery_locks_follow_the_contract() -> None:
    outbox_id = uuid4()
    aggregate_id = uuid4()

    assert delivery_queueing_lock("tests.first", outbox_id) == f"tests.first:{outbox_id}"
    assert delivery_lock("tests.first", aggregate_id) == f"tests.first:{aggregate_id}"


# procrastinate schema revision


def test_schema_revision_sql_is_the_pinned_package_schema() -> None:
    assert version("procrastinate") == PROCRASTINATE_VERSION
    assert PROCRASTINATE_SCHEMA_SQL.read_text(encoding="utf-8") == SchemaManager.get_schema()
    assert f"procrastinate=={PROCRASTINATE_VERSION}" in (
        (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    )


def test_schema_revision_runs_every_statement_of_the_package_schema() -> None:
    statements = procrastinate_schema_statements()
    script = PROCRASTINATE_SCHEMA_SQL.read_text(encoding="utf-8")

    assert sum(statement.count("CREATE TABLE") for statement in statements) == script.count(
        "CREATE TABLE"
    )
    assert sum("CREATE FUNCTION" in statement for statement in statements) == script.count(
        "\nCREATE FUNCTION"
    )
    assert statements[-1].startswith("CREATE TRIGGER procrastinate_trigger_delete_jobs_v1")


def test_sql_splitter_keeps_semicolons_inside_bodies_strings_and_comments() -> None:
    script = """
        -- a comment; with a semicolon
        CREATE FUNCTION f() RETURNS void LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM 1; -- inside the body
        END;
        $$;
        /* block; comment */
        INSERT INTO t VALUES ('a;b', 'it''s; fine');
        CREATE FUNCTION g() RETURNS text AS $body$ SELECT ';' $body$ LANGUAGE sql;
        SELECT "odd;name" FROM t
    """

    statements = split_sql_statements(script)

    assert len(statements) == 4
    assert statements[0].endswith("$$")
    assert "PERFORM 1;" in statements[0]
    assert statements[1].endswith("VALUES ('a;b', 'it''s; fine')")
    assert statements[2].startswith("CREATE FUNCTION g()")
    assert statements[3] == 'SELECT "odd;name" FROM t'


def test_sql_splitter_reads_backslash_escapes_only_in_escape_strings() -> None:
    escaped = split_sql_statements(r"SELECT E'it\'s; one'; SELECT e'\\'; SELECT 3")
    plain = split_sql_statements(r"SELECT 'ends with \'; SELECT 3")

    assert escaped == [r"SELECT E'it\'s; one'", r"SELECT e'\\'", "SELECT 3"]
    assert plain == [r"SELECT 'ends with \'", "SELECT 3"]


@pytest.mark.parametrize(
    "script", ["SELECT 'open", "SELECT 1 /* open", "DO $$ BEGIN", r"SELECT E'open\'"]
)
def test_sql_splitter_rejects_an_unterminated_script(script: str) -> None:
    with pytest.raises(SqlScriptError):
        split_sql_statements(script)


# Process boundaries


def test_api_process_does_not_import_psycopg_or_procrastinate() -> None:
    probe = (
        "import sys, main\n"
        "leaked = sorted(name for name in sys.modules "
        "if name.split('.')[0] in {'psycopg', 'psycopg_pool', 'procrastinate'})\n"
        "print(','.join(leaked))\n"
    )
    from tests.mock_environment import MOCK_ENVIRONMENT

    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=ROOT,
        env={**MOCK_ENVIRONMENT, "PATH": ""},
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.strip() == ""


def test_worker_heartbeat_is_fresh_only_shortly_after_a_poll(tmp_path: Path) -> None:
    from app.worker import heartbeat_is_fresh

    heartbeat = tmp_path / "heartbeat"

    assert not heartbeat_is_fresh(heartbeat)
    heartbeat.touch()
    beat_at = heartbeat.stat().st_mtime
    assert heartbeat_is_fresh(heartbeat, max_age_seconds=30, now=beat_at + 29)
    assert not heartbeat_is_fresh(heartbeat, max_age_seconds=30, now=beat_at + 31)


def test_worker_health_command_fails_without_a_heartbeat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import worker

    monkeypatch.setattr(worker, "HEARTBEAT_PATH", tmp_path / "heartbeat")

    assert worker.main(["health"]) == 1
    (tmp_path / "heartbeat").touch()
    assert worker.main(["health"]) == 0


def test_worker_options_come_from_the_settings() -> None:
    from app.core.config import get_settings
    from app.worker import HEARTBEAT_PATH, WorkerOptions

    settings = get_settings().model_copy(
        update={
            "worker_concurrency": 7,
            "outbox_poll_interval_seconds": 0.25,
            "outbox_batch_size": 33,
        }
    )

    options = WorkerOptions.from_settings(settings)

    assert (options.concurrency, options.poll_interval_seconds, options.batch_size) == (
        7,
        0.25,
        33,
    )
    assert options.heartbeat_path == HEARTBEAT_PATH
    assert options.max_attempts == MAX_ATTEMPTS


def test_example_env_documents_the_worker_connection_count() -> None:
    example = (ROOT / "config" / "run" / "config.example.env").read_text(encoding="utf-8")

    assert "2 x WORKER_CONCURRENCY + 5 PostgreSQL connections" in example


def test_local_stack_runs_the_worker_after_migrations_with_a_healthcheck() -> None:
    services = yaml.safe_load((ROOT / "compose.local.yml").read_text(encoding="utf-8"))["services"]
    worker = services["worker"]

    assert worker["command"] == ["python", "-m", "app.worker"]
    assert worker["depends_on"]["migrate"] == {"condition": "service_completed_successfully"}
    assert worker["depends_on"]["postgres"] == {"condition": "service_healthy"}
    assert worker["healthcheck"]["test"] == ["CMD", "python", "-m", "app.worker", "health"]
    assert "ports" not in worker
