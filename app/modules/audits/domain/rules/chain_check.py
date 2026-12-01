from collections.abc import Iterable
from uuid import UUID

from app.modules.audits.domain.entities import StoredActionEntry
from app.modules.audits.domain.rules.entry_hash import compute_entry_hash


def first_broken_entry(
    previous_hash: str | None, entries: Iterable[StoredActionEntry]
) -> UUID | None:
    """The id of the first entry whose stored hash does not match its row, or whose stored
    `prev_hash` is not the hash of the entry before it; none when the segment is intact.

    `entries` are in `seq` order. `previous_hash` is the `entry_hash` of the entry just before
    the first one, or none when the first one opens the log (D-28).
    """
    expected_prev = previous_hash
    for entry in entries:
        if entry.prev_hash != expected_prev:
            return entry.fields.id
        if compute_entry_hash(entry.prev_hash, entry.fields) != entry.entry_hash:
            return entry.fields.id
        expected_prev = entry.entry_hash
    return None
