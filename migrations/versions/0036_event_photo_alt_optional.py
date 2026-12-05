"""event photo alt text optional

Founder decision 2026-12-05: the alt text of an event photo is optional, and the client sends one
shared description for all photos of an event. Drops `ck_event_photos_alt_text` (length >= 1); the
column stays NOT NULL and an empty string means no description.

The downgrade restores the check as NOT VALID, so rows saved without a description survive it.

Revision ID: 0036_event_photo_alt_optional
Revises: 0035_notifications_schema
Create Date: 2026-12-05 10:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0036_event_photo_alt_optional"
down_revision: str | Sequence[str] | None = "0035_notifications_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_event_photos_alt_text"), "event_photos", type_="check")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE event_photos ADD CONSTRAINT ck_event_photos_alt_text "
        "CHECK (char_length(alt_text) >= 1) NOT VALID"
    )
