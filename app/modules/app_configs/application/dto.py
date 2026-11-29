from dataclasses import dataclass
from datetime import datetime

from app.common.client_limits import ClientLimits
from app.modules.app_configs.domain.entities import AppVersionRecord, MapConfigRecord
from app.modules.app_configs.domain.rules.maintenance_window import VisibleMaintenance
from app.modules.app_configs.domain.rules.version_gate import UpdateState


@dataclass(frozen=True)
class VersionGateDto:
    version: AppVersionRecord
    update: UpdateState


@dataclass(frozen=True)
class AppConfigDto:
    version_gate: VersionGateDto | None
    map: MapConfigRecord
    limits: ClientLimits
    maintenance: VisibleMaintenance | None
    fetched_at: datetime
