import json
from collections.abc import Mapping
from pathlib import Path

from app.common.exceptions.registry import ContractErrorCode, ErrorRegistry, ErrorRegistryError
from app.modules.analytics.api.errors import ERROR_STATUS as ANALYTICS_ERROR_STATUS
from app.modules.app_configs.api.errors import ERROR_STATUS as APP_CONFIGS_ERROR_STATUS
from app.modules.attendances.api.errors import ERROR_STATUS as ATTENDANCES_ERROR_STATUS
from app.modules.audits.api.errors import ERROR_STATUS as AUDITS_ERROR_STATUS
from app.modules.auth.api.errors import ERROR_STATUS as AUTH_ERROR_STATUS
from app.modules.blocks.api.errors import ERROR_STATUS as BLOCKS_ERROR_STATUS
from app.modules.catalogs.api.errors import ERROR_STATUS as CATALOGS_ERROR_STATUS
from app.modules.chats.api.errors import ERROR_STATUS as CHATS_ERROR_STATUS
from app.modules.events.api.errors import ERROR_STATUS as EVENTS_ERROR_STATUS
from app.modules.geo.api.errors import ERROR_STATUS as GEO_ERROR_STATUS
from app.modules.incidents.api.errors import ERROR_STATUS as INCIDENTS_ERROR_STATUS
from app.modules.invitations.api.errors import ERROR_STATUS as INVITATIONS_ERROR_STATUS
from app.modules.legal_documents.api.errors import ERROR_STATUS as LEGAL_DOCUMENTS_ERROR_STATUS
from app.modules.media.api.errors import ERROR_STATUS as MEDIA_ERROR_STATUS
from app.modules.notifications.api.errors import ERROR_STATUS as NOTIFICATIONS_ERROR_STATUS
from app.modules.participations.api.errors import ERROR_STATUS as PARTICIPATIONS_ERROR_STATUS
from app.modules.places.api.errors import ERROR_STATUS as PLACES_ERROR_STATUS
from app.modules.plans.api.errors import ERROR_STATUS as PLANS_ERROR_STATUS
from app.modules.reports.api.errors import ERROR_STATUS as REPORTS_ERROR_STATUS
from app.modules.requests.api.errors import ERROR_STATUS as REQUESTS_ERROR_STATUS
from app.modules.users.api.errors import ERROR_STATUS as USERS_ERROR_STATUS

CONTRACT_ERROR_REGISTRY_PATH = (
    Path(__file__).resolve().parents[2] / "docs" / "api" / "error-registry.json"
)

MODULE_ERROR_STATUS: Mapping[str, Mapping[str, int]] = {
    "analytics": ANALYTICS_ERROR_STATUS,
    "app_configs": APP_CONFIGS_ERROR_STATUS,
    "attendances": ATTENDANCES_ERROR_STATUS,
    "audits": AUDITS_ERROR_STATUS,
    "auth": AUTH_ERROR_STATUS,
    "blocks": BLOCKS_ERROR_STATUS,
    "catalogs": CATALOGS_ERROR_STATUS,
    "chats": CHATS_ERROR_STATUS,
    "events": EVENTS_ERROR_STATUS,
    "geo": GEO_ERROR_STATUS,
    "incidents": INCIDENTS_ERROR_STATUS,
    "invitations": INVITATIONS_ERROR_STATUS,
    "legal_documents": LEGAL_DOCUMENTS_ERROR_STATUS,
    "participations": PARTICIPATIONS_ERROR_STATUS,
    "media": MEDIA_ERROR_STATUS,
    "notifications": NOTIFICATIONS_ERROR_STATUS,
    "places": PLACES_ERROR_STATUS,
    "plans": PLANS_ERROR_STATUS,
    "reports": REPORTS_ERROR_STATUS,
    "requests": REQUESTS_ERROR_STATUS,
    "users": USERS_ERROR_STATUS,
}

# Template codes the contract registry does not know. Empty since the users template was
# retired (story 3-11); a module code must be in the contract registry.
LEGACY_TEMPLATE_CODES: frozenset[str] = frozenset()


def load_contract_error_registry(
    path: Path = CONTRACT_ERROR_REGISTRY_PATH,
) -> dict[str, ContractErrorCode]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {
            str(code): ContractErrorCode(status=int(entry["status"]), owner=str(entry["owner"]))
            for code, entry in raw.items()
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ErrorRegistryError(f"cannot read the contract error registry {path}: {exc}") from exc


def build_error_registry(
    module_maps: Mapping[str, Mapping[str, int]] | None = None,
    *,
    contract: Mapping[str, ContractErrorCode] | None = None,
    legacy_codes: frozenset[str] | None = None,
) -> ErrorRegistry:
    """Merge every module's codes with the framework codes and check them against the contract."""
    registry = ErrorRegistry.merge(MODULE_ERROR_STATUS if module_maps is None else module_maps)
    registry.validate(
        load_contract_error_registry() if contract is None else contract,
        LEGACY_TEMPLATE_CODES if legacy_codes is None else legacy_codes,
    )
    return registry
