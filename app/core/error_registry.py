import json
from collections.abc import Mapping
from pathlib import Path

from app.common.exceptions.registry import ContractErrorCode, ErrorRegistry, ErrorRegistryError
from app.modules.auth.api.errors import ERROR_STATUS as AUTH_ERROR_STATUS
from app.modules.users.api.errors import ERROR_STATUS as USERS_ERROR_STATUS

CONTRACT_ERROR_REGISTRY_PATH = (
    Path(__file__).resolve().parents[2] / "docs" / "api" / "error-registry.json"
)

MODULE_ERROR_STATUS: Mapping[str, Mapping[str, int]] = {
    "auth": AUTH_ERROR_STATUS,
    "users": USERS_ERROR_STATUS,
}

# Template codes the contract registry does not know. Shrink-only: a code leaves this set when
# its module story replaces it with a contract code; nothing is ever added.
LEGACY_TEMPLATE_CODES: frozenset[str] = frozenset(
    {
        "INVALID_AVATAR_UPLOAD",
        "INVALID_CREDENTIALS",
        "INVALID_LOGIN_REQUEST",
        "INVALID_OTP",
        "INVALID_REFRESH_TOKEN",
        "INVALID_USER_STATUS_TRANSITION",
        "LOGIN_REQUEST_ALREADY_USED",
        "OTP_EXPIRED",
        "OTP_RECIPIENT_REJECTED",
        "SESSION_ALREADY_REVOKED",
        "TOO_MANY_ATTEMPTS",
        "USER_PREFERENCES_ALREADY_EXISTS",
        "USER_PREFERENCES_NOT_FOUND",
        "USER_PROFILE_ALREADY_EXISTS",
        "USER_PROFILE_NOT_FOUND",
    }
)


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
