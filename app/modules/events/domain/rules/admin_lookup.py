"""Rules of the staff event lookup (events.admin.yaml `admin_events_list_events`)."""

from typing import Final

ADMIN_SORT_KEYS: Final = ("start_at", "created_at", "review_due_at")
ADMIN_DEFAULT_SORT_KEY: Final = "start_at"
