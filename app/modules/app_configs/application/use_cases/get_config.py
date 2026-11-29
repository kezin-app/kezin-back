from app.common.client_limits import CLIENT_LIMITS
from app.common.clock import Clock, utc_now
from app.modules.app_configs.application.dto import AppConfigDto, VersionGateDto
from app.modules.app_configs.domain.interfaces.repositories import AppConfigRepository
from app.modules.app_configs.domain.rules.maintenance_window import visible_maintenance
from app.modules.app_configs.domain.rules.version_gate import (
    parse_version,
    parse_version_or_none,
    update_state,
)


class GetConfigUseCase:
    """`app_configs_get_config` (BRQ-01 S9.1-S9.4; BRQ-14 S3.4).

    Design notes: read-only; reads the clock once (`fetched_at`, also the instant the
    maintenance window is judged against); reads the platform's version row, the map row and the
    maintenance row, no lock, no commit. A missing platform header gives no version gate; a
    missing app version gives `none`. The server never refuses an old client (Q-APPCONFIG-1).
    """

    def __init__(self, repository: AppConfigRepository, *, clock: Clock = utc_now) -> None:
        self._repository = repository
        self._clock = clock

    async def execute(self, platform: str | None, app_version: str | None) -> AppConfigDto:
        fetched_at = self._clock()
        gate: VersionGateDto | None = None
        if platform is not None:
            record = await self._repository.get_version(platform)
            if record is not None:
                state = update_state(
                    platform,
                    parse_version_or_none(app_version),
                    parse_version(record.minimum_version),
                    parse_version(record.latest_version),
                )
                gate = VersionGateDto(version=record, update=state)
        window = await self._repository.get_maintenance_window()
        return AppConfigDto(
            version_gate=gate,
            map=await self._repository.get_map_config(),
            limits=CLIENT_LIMITS,
            maintenance=visible_maintenance(window.starts_at, window.ends_at, fetched_at),
            fetched_at=fetched_at,
        )
