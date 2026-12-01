"""Role declaration of an admin route (BRQ-13 R11, AC8; DEC-C10).

`require_staff_roles(*roles)` is the only way a `/v1/admin` route names who may call it; it
returns the validated `StaffPrincipal`. The guard itself lives in `app/common/authorization`
and the staff token validation in `app/core/authentication.py`; this module is the one import
point for admin stories.
"""

from app.common.authorization.staff_guard import staff_role_guard
from app.core.authentication import ALL_STAFF_ROLES, CurrentStaffDep, require_staff_roles

__all__ = ["ALL_STAFF_ROLES", "CurrentStaffDep", "require_staff_roles", "staff_role_guard"]
