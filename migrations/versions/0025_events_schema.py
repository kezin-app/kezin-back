"""events schema

The events contract schema (events.md §2): `events`, `event_photos`, `event_changes`,
`event_state_transitions` and `event_saves`. Enums are CHECK constraints, every CHECK is created
valid on the empty tables (never `NOT VALID`), and there is no cross-module foreign key:
`organizer_id`, `category_id`, `city_id`, `district_id`, `location_place_id`, `media_id`,
`actor_id`, `case_id` and `user_id` belong to other modules. `search_text` is a stored generated
column behind a `pg_trgm` GIN index, so `ILIKE '%q%'` search is case-insensitive without
stemming. `pg_trgm` and PostGIS exist since revisions 0001 and 0010.

The downgrade drops the five tables.

Revision ID: 0025_events_schema
Revises: 0024_reports_schema
Create Date: 2026-11-30 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geography
from sqlalchemy.dialects import postgresql

revision: str = "0025_events_schema"
down_revision: str | Sequence[str] | None = "0024_reports_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATE_LIST = "('draft', 'under_review', 'published', 'hidden', 'cancelled', 'completed')"
ACTOR_KINDS = "('organizer', 'moderator', 'system')"
FEED_PREDICATE = "state = 'published' AND type = 'public' AND deleted_at IS NULL"
MEETING_POINT_CHECK = (
    "(meeting_point_address IS NULL AND meeting_point_point IS NULL "
    "AND meeting_point_note IS NULL) "
    "OR (meeting_point_address IS NOT NULL AND meeting_point_point IS NOT NULL)"
)
RESTRICTION_JUSTIFICATION_CHECK = (
    "(restriction_age_min IS NULL AND restriction_age_max IS NULL "
    "AND restriction_gender IS NULL) OR restriction_justification IS NOT NULL"
)


def _point() -> Geography:
    return Geography(geometry_type="POINT", srid=4326, spatial_index=False)


def _flag(name: str) -> sa.Column:
    return sa.Column(name, sa.Boolean(), server_default=sa.text("false"), nullable=False)


def _timestamp(name: str, *, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    _create_events()
    _create_event_photos()
    _create_event_changes()
    _create_event_state_transitions()
    _create_event_saves()


def downgrade() -> None:
    op.drop_table("event_saves")
    op.drop_table("event_state_transitions")
    op.drop_table("event_changes")
    op.drop_table("event_photos")
    op.drop_table("events")


def _create_events() -> None:
    op.create_table(
        "events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organizer_id", sa.Uuid(), nullable=False),
        sa.Column("client_draft_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.String(length=8), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=80), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.Column("languages", sa.ARRAY(sa.String(length=8)), nullable=False),
        sa.Column("city_id", sa.Uuid(), nullable=False),
        sa.Column("district_id", sa.Uuid(), nullable=True),
        _timestamp("start_at", nullable=False),
        _timestamp("end_at", nullable=False),
        sa.Column("location_place_id", sa.Uuid(), nullable=True),
        sa.Column("location_address", sa.String(length=300), nullable=False),
        sa.Column("location_point", _point(), nullable=False),
        sa.Column("meeting_point_address", sa.String(length=300), nullable=True),
        sa.Column("meeting_point_point", _point(), nullable=True),
        sa.Column("meeting_point_note", sa.String(length=200), nullable=True),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("join_policy", sa.String(length=8), nullable=False),
        _flag("join_policy_adjusted"),
        sa.Column("restriction_age_min", sa.SmallInteger(), nullable=True),
        sa.Column("restriction_age_max", sa.SmallInteger(), nullable=True),
        sa.Column("restriction_gender", sa.String(length=8), nullable=True),
        sa.Column("restriction_justification", sa.String(length=32), nullable=True),
        sa.Column("skill_level", sa.String(length=16), nullable=True),
        sa.Column("equipment", sa.String(length=300), nullable=True),
        sa.Column("cost_amount_kzt", sa.Integer(), nullable=True),
        sa.Column("cost_covers", sa.String(length=200), nullable=True),
        sa.Column("cost_how_paid", sa.String(length=200), nullable=True),
        sa.Column("review_reasons", sa.ARRAY(sa.String(length=32)), nullable=True),
        _flag("always_review"),
        _timestamp("review_requested_at"),
        _timestamp("review_target_due_at"),
        _timestamp("review_due_at"),
        _flag("post_review_flagged"),
        sa.Column("return_reason", sa.String(length=1000), nullable=True),
        sa.Column("hidden_reason", sa.String(length=1000), nullable=True),
        _timestamp("removed_at"),
        _timestamp("first_published_at"),
        sa.Column("review_round", sa.Integer(), server_default=sa.text("0"), nullable=False),
        _flag("unpublished_by_account_status"),
        _timestamp("published_at"),
        _timestamp("started_emitted_at"),
        _timestamp("cancelled_at"),
        sa.Column("cancel_reason_code", sa.String(length=32), nullable=True),
        sa.Column("cancel_reason_text", sa.String(length=500), nullable=True),
        sa.Column("cancelled_by", sa.String(length=16), nullable=True),
        sa.Column("cancellation_counted", sa.Boolean(), nullable=True),
        _timestamp("completed_at"),
        sa.Column(
            "search_text",
            sa.Text(),
            sa.Computed("lower(title || ' ' || description)", persisted=True),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        _timestamp("deleted_at"),
        sa.CheckConstraint("type IN ('public', 'private')", name=op.f("ck_events_type")),
        sa.CheckConstraint(f"state IN {STATE_LIST}", name=op.f("ck_events_state")),
        sa.CheckConstraint("char_length(title) >= 5", name=op.f("ck_events_title")),
        sa.CheckConstraint("char_length(description) >= 20", name=op.f("ck_events_description")),
        sa.CheckConstraint(
            "languages <@ ARRAY['ru', 'kk', 'en', 'other']::varchar[] "
            "AND cardinality(languages) >= 1",
            name=op.f("ck_events_languages"),
        ),
        sa.CheckConstraint("end_at > start_at", name=op.f("ck_events_end_after_start")),
        sa.CheckConstraint(MEETING_POINT_CHECK, name=op.f("ck_events_meeting_point")),
        sa.CheckConstraint("capacity >= 2", name=op.f("ck_events_capacity")),
        sa.CheckConstraint(
            "join_policy IN ('open', 'approval')", name=op.f("ck_events_join_policy")
        ),
        sa.CheckConstraint(
            "NOT (type = 'public' AND capacity = 2 AND join_policy = 'open')",
            name=op.f("ck_events_public_pair_needs_approval"),
        ),
        sa.CheckConstraint("restriction_age_min >= 18", name=op.f("ck_events_restriction_age_min")),
        sa.CheckConstraint(
            "restriction_age_max >= restriction_age_min",
            name=op.f("ck_events_restriction_age_max"),
        ),
        sa.CheckConstraint(
            "restriction_gender IN ('female', 'male')", name=op.f("ck_events_restriction_gender")
        ),
        sa.CheckConstraint(
            "restriction_justification IN ('comfort_and_trust_in_group', "
            "'age_appropriate_activity', 'venue_or_legal_requirement')",
            name=op.f("ck_events_restriction_justification_value"),
        ),
        sa.CheckConstraint(
            RESTRICTION_JUSTIFICATION_CHECK, name=op.f("ck_events_restriction_justification")
        ),
        sa.CheckConstraint(
            "skill_level IN ('any', 'beginner', 'intermediate', 'advanced')",
            name=op.f("ck_events_skill_level"),
        ),
        sa.CheckConstraint("cost_amount_kzt >= 0", name=op.f("ck_events_cost_amount_kzt")),
        sa.CheckConstraint(
            "(cost_amount_kzt IS NULL) = (cost_covers IS NULL)", name=op.f("ck_events_cost_details")
        ),
        sa.CheckConstraint(
            "review_reasons <@ ARRAY['pilot', 'two_person', 'gender_restricted', "
            "'stop_word_ambiguous', 'stop_word_auto_hidden']::varchar[]",
            name=op.f("ck_events_review_reasons"),
        ),
        sa.CheckConstraint(
            "cancel_reason_code IN ('weather_or_force_majeure', 'not_enough_participants', "
            "'organizer_cannot_attend', 'venue_unavailable', 'other', 'account_deleted', "
            "'moderator_decision')",
            name=op.f("ck_events_cancel_reason_code"),
        ),
        sa.CheckConstraint(
            "state <> 'cancelled' OR cancel_reason_code IS NOT NULL",
            name=op.f("ck_events_cancelled_reason"),
        ),
        sa.CheckConstraint(
            "cancel_reason_code IS DISTINCT FROM 'other' OR cancel_reason_text IS NOT NULL",
            name=op.f("ck_events_cancel_reason_text"),
        ),
        sa.CheckConstraint(
            "cancelled_by IN ('organizer', 'moderator', 'system')",
            name=op.f("ck_events_cancelled_by"),
        ),
        sa.CheckConstraint(
            "deleted_at IS NULL OR first_published_at IS NULL",
            name=op.f("ck_events_deleted_never_published"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_events")),
        sa.UniqueConstraint("organizer_id", "client_draft_id", name=op.f("uq_events_organizer_id")),
    )
    op.create_index(
        "ix_events_feed_city_start",
        "events",
        ["city_id", "start_at"],
        postgresql_where=sa.text(FEED_PREDICATE),
    )
    op.create_index(
        "ix_events_feed_category_start",
        "events",
        ["category_id", "start_at"],
        postgresql_where=sa.text(FEED_PREDICATE),
    )
    op.create_index(
        "ix_events_location_point", "events", ["location_point"], postgresql_using="gist"
    )
    op.create_index(
        "ix_events_search_text_trgm",
        "events",
        ["search_text"],
        postgresql_using="gin",
        postgresql_ops={"search_text": "gin_trgm_ops"},
    )
    op.create_index("ix_events_languages", "events", ["languages"], postgresql_using="gin")
    op.create_index(
        "ix_events_review_due",
        "events",
        ["state", "review_due_at"],
        postgresql_where=sa.text("state = 'under_review'"),
    )
    op.create_index(
        "ix_events_completion",
        "events",
        ["state", "end_at"],
        postgresql_where=sa.text("state = 'published'"),
    )
    op.create_index(
        "ix_events_start_emission",
        "events",
        ["state", "start_at"],
        postgresql_where=sa.text("started_emitted_at IS NULL"),
    )
    op.create_index("ix_events_organizer_state", "events", ["organizer_id", "state"])
    op.create_index(
        "ix_events_place_start",
        "events",
        ["location_place_id", "start_at"],
        postgresql_where=sa.text("state = 'published' AND type = 'public'"),
    )


def _create_event_photos() -> None:
    op.create_table(
        "event_photos",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("media_id", sa.Uuid(), nullable=False),
        sa.Column("alt_text", sa.String(length=120), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint("char_length(alt_text) >= 1", name=op.f("ck_event_photos_alt_text")),
        sa.CheckConstraint("position BETWEEN 0 AND 4", name=op.f("ck_event_photos_position")),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_event_photos_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_event_photos")),
        sa.UniqueConstraint("event_id", "position", name=op.f("uq_event_photos_event_id")),
    )


def _create_event_changes() -> None:
    op.create_table(
        "event_changes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("changed_fields", sa.ARRAY(sa.String(length=32)), nullable=False),
        sa.Column("old_values", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        _timestamp("changed_at", nullable=False),
        sa.Column("within_two_hours_of_start", sa.Boolean(), nullable=False),
        sa.Column("confirmed_count_at_change", sa.Integer(), nullable=False),
        sa.Column(
            "left_after_change_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        _flag("counted_as_cancellation"),
        sa.ForeignKeyConstraint(
            ["event_id"], ["events.id"], name=op.f("fk_event_changes_event_id_events")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_event_changes")),
    )
    op.create_index(
        "ix_event_changes_event_changed_at", "event_changes", ["event_id", "changed_at"]
    )


def _create_event_state_transitions() -> None:
    op.create_table(
        "event_state_transitions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("from_state", sa.String(length=16), nullable=True),
        sa.Column("to_state", sa.String(length=16), nullable=False),
        sa.Column("actor_kind", sa.String(length=16), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        _timestamp("created_at", nullable=False),
        sa.CheckConstraint(
            f"from_state IN {STATE_LIST}", name=op.f("ck_event_state_transitions_from_state")
        ),
        sa.CheckConstraint(
            f"to_state IN {STATE_LIST}", name=op.f("ck_event_state_transitions_to_state")
        ),
        sa.CheckConstraint(
            f"actor_kind IN {ACTOR_KINDS}", name=op.f("ck_event_state_transitions_actor_kind")
        ),
        sa.ForeignKeyConstraint(
            ["event_id"], ["events.id"], name=op.f("fk_event_state_transitions_event_id_events")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_event_state_transitions")),
    )
    op.create_index(
        "ix_event_state_transitions_event_created",
        "event_state_transitions",
        ["event_id", "created_at"],
    )


def _create_event_saves() -> None:
    op.create_table(
        "event_saves",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_event_saves_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "event_id", name=op.f("pk_event_saves")),
    )
    op.create_index("ix_event_saves_user_created", "event_saves", ["user_id", "created_at"])
