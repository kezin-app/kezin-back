from app.modules.app_configs.domain.entities import AdminMaintenanceWindowRecord
from app.modules.app_configs.domain.interfaces.repositories import (
    AdminMaintenanceWindowRepository,
)


class GetMaintenanceUseCase:
    """`admin_app_configs_get_maintenance` (app_configs.admin.yaml; BRQ-01 S9 step 5, R19; CA-1).

    Roles: super_admin, admin, moderator, support (read-only). Not access-logged: the config is
    not personal data. No lock, no commit.
    """

    def __init__(self, maintenance: AdminMaintenanceWindowRepository) -> None:
        self._maintenance = maintenance

    async def execute(self) -> AdminMaintenanceWindowRecord:
        return await self._maintenance.get()
