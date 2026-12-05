from app.modules.app_configs.domain.entities import AdminMapConfigRecord
from app.modules.app_configs.domain.interfaces.repositories import AdminMapConfigRepository


class GetMapConfigUseCase:
    """`admin_app_configs_get_map_config` (app_configs.admin.yaml; BRQ-14 S3.4, R7, A8).

    Roles: super_admin, admin, moderator, support (read-only). Not access-logged: the config is
    not personal data. No lock, no commit.
    """

    def __init__(self, map_config: AdminMapConfigRepository) -> None:
        self._map_config = map_config

    async def execute(self) -> AdminMapConfigRecord:
        return await self._map_config.get()
