"""The staff principal of an admin route.

`StaffPrincipal` and `StaffRole` are owned by `app/common/authorization` (story 13-4); the kit
names them so an admin story imports every admin building block from `app.common.admin`.
"""

from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole

__all__ = ["StaffPrincipal", "StaffRole"]
