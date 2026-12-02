"""The contract's `AdminStaffRef` (components/admin.yaml): a staff member named in an admin view
(actor, assignee, decider)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

AdminUserRoleValue = Literal["user", "support", "moderator", "admin", "super_admin"]


class AdminStaffRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    display_name: str = Field(..., max_length=40)
    role: AdminUserRoleValue

    @classmethod
    def of(cls, user_id: UUID, display_name: str | None, role: str) -> AdminStaffRef:
        """A staff row erased of its name shows an empty one, never the person's data."""
        return cls(
            user_id=user_id,
            display_name=display_name or "",
            role=role,  # type: ignore[arg-type]
        )
