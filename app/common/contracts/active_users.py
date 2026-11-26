"""Active-user count port. Owner: auth. Consumer: analytics (regulator user counter, BRQ-13 S4
steps 1-2; admin-surface CR 9).

Counts only: no method returns a user id (BRQ-13 R14).
"""

from dataclasses import dataclass
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class KzActiveUserCount:
    count: int
    method_version: str


class ActiveUserCountReader(Protocol):
    async def count_kz_active_users(self, day: date) -> KzActiveUserCount: ...

    async def count_kz_active_users_in_month(self, month: str) -> int: ...  # "YYYY-MM"
