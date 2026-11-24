from pathlib import Path

import pytest
from alembic.script import ScriptDirectory

from migrations.revision_ids import (
    REVISION_ID_MAX_LENGTH,
    InvalidRevisionIdError,
    next_revision_id,
    revision_number,
)
from tests.migration_helpers import alembic_config


def test_first_revision_starts_the_sequence() -> None:
    assert next_revision_id(None, "baseline") == "0001_baseline"


def test_next_revision_follows_the_current_head() -> None:
    assert next_revision_id("0001_baseline", "add outbox events") == "0002_add_outbox_events"


def test_message_is_normalized_to_a_lowercase_slug() -> None:
    assert next_revision_id("0009_previous", "  Add Event-Inbox!  ") == "0010_add_event_inbox"


@pytest.mark.parametrize("message", [None, "", "!!!"])
def test_missing_message_keeps_the_ordered_number(message: str | None) -> None:
    assert next_revision_id("0001_baseline", message) == "0002"


def test_revision_id_longer_than_the_version_column_is_rejected() -> None:
    with pytest.raises(InvalidRevisionIdError):
        next_revision_id("0001_baseline", "x" * REVISION_ID_MAX_LENGTH)


@pytest.mark.parametrize("revision_id", ["a1b2c3d4e5f6", "1_baseline", "0001-baseline", "0001_"])
def test_head_outside_the_convention_is_rejected(revision_id: str) -> None:
    with pytest.raises(InvalidRevisionIdError):
        revision_number(revision_id)


def test_revision_number_reads_the_ordered_prefix() -> None:
    assert revision_number("0042_add_events") == 42


def test_revision_history_is_linear_with_a_single_head() -> None:
    history = ScriptDirectory.from_config(alembic_config())

    scripts = list(reversed(list(history.walk_revisions("base", "heads"))))

    assert len(history.get_heads()) == 1
    assert [revision_number(script.revision) for script in scripts] == list(
        range(1, len(scripts) + 1)
    )


def test_revision_files_are_named_after_ids_that_fit_the_version_column() -> None:
    history = ScriptDirectory.from_config(alembic_config())

    scripts = list(history.walk_revisions("base", "heads"))

    assert scripts
    for script in scripts:
        assert Path(script.path).stem == script.revision
        assert len(script.revision) <= REVISION_ID_MAX_LENGTH
