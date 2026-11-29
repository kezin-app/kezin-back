from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

COMMON_OWNER = "common"

# Codes the contract registry assigns to one module that the platform or another module emits,
# mapped to that owner; the platform registers them, so the emitters share one status. The
# restricted-session gate in `app.common.authorization` answers every route without
# `RestrictedSessionAllowed` with the account codes (AD-18), and users raises
# `CATALOG_ITEM_INVALID` for the catalogs it validates before that module exists; geo raises
# `CITY_INVALID` for the same reason (catalogs story 2 registers both). The owner
# module never registers them. The startup owner check allows exactly these codes and owners.
FRAMEWORK_EMITTED_MODULE_CODES: Mapping[str, str] = MappingProxyType(
    {
        "ACCOUNT_BANNED": "auth",
        "ACCOUNT_SUSPENDED": "auth",
        "CATALOG_ITEM_INVALID": "catalogs",
        "CITY_INVALID": "catalogs",
    }
)

# Every code the contract registry assigns to `common`, plus FRAMEWORK_EMITTED_MODULE_CODES.
# Statuses are validated against docs/api/error-registry.json at startup; some codes get their
# emitter in a later story.
FRAMEWORK_ERROR_STATUS: Mapping[str, int] = MappingProxyType(
    {
        "ACCOUNT_BANNED": 403,
        "ACCOUNT_SUSPENDED": 403,
        "ADMIN_CASE_LINK_INVALID": 422,
        "CATALOG_ITEM_INVALID": 422,
        "CITY_INVALID": 422,
        "DEPENDENCY_UNAVAILABLE": 503,
        "FORBIDDEN": 403,
        "IDEMPOTENCY_KEY_IN_PROGRESS": 409,
        "IDEMPOTENCY_KEY_REUSED": 409,
        "INTERNAL_ERROR": 500,
        "INVALID_SORT_KEY": 422,
        "INVALID_TOKEN": 401,
        "METHOD_NOT_ALLOWED": 405,
        "PAYLOAD_TOO_LARGE": 413,
        "RATE_LIMITED": 429,
        "ROUTE_NOT_FOUND": 404,
        "SESSION_REVOKED": 401,
        "TOKEN_EXPIRED": 401,
        "VALIDATION_FAILED": 422,
    }
)

# Framework HTTP errors (routing, security helpers, body parsing) carry no code of their own.
# A status missing here is a defect and is answered with INTERNAL_ERROR.
FRAMEWORK_HTTP_STATUS_CODES: Mapping[int, str] = MappingProxyType(
    {
        400: "VALIDATION_FAILED",
        401: "INVALID_TOKEN",
        403: "FORBIDDEN",
        404: "ROUTE_NOT_FOUND",
        405: "METHOD_NOT_ALLOWED",
        413: "PAYLOAD_TOO_LARGE",
        429: "RATE_LIMITED",
        503: "DEPENDENCY_UNAVAILABLE",
    }
)


class ErrorRegistryError(RuntimeError):
    """The error code registration is inconsistent; the application must not start."""


@dataclass(frozen=True, slots=True)
class ContractErrorCode:
    status: int
    owner: str


class ErrorRegistry:
    """The only source of the HTTP status of an error code."""

    def __init__(self, statuses: Mapping[str, int], owners: Mapping[str, str]) -> None:
        self._statuses = dict(statuses)
        self._owners = dict(owners)

    @classmethod
    def merge(cls, module_maps: Mapping[str, Mapping[str, int]]) -> ErrorRegistry:
        """Merge the framework map with each module's `ERROR_STATUS`; a code has one owner."""
        if COMMON_OWNER in module_maps:
            raise ErrorRegistryError(f"'{COMMON_OWNER}' is reserved for the framework error map")
        statuses: dict[str, int] = {}
        owners: dict[str, str] = {}
        sources = {COMMON_OWNER: FRAMEWORK_ERROR_STATUS, **module_maps}
        for owner, error_status in sources.items():
            for code, status in error_status.items():
                if code in statuses:
                    raise ErrorRegistryError(
                        f"error code {code} is registered twice: by {owners[code]} and by {owner}"
                    )
                if isinstance(status, bool) or not isinstance(status, int):
                    raise ErrorRegistryError(
                        f"error code {code} registered by {owner} has a non-integer status "
                        f"{status!r}"
                    )
                if not 400 <= status <= 599:
                    raise ErrorRegistryError(
                        f"error code {code} registered by {owner} has status {status}, "
                        "expected 400-599"
                    )
                statuses[code] = status
                owners[code] = owner
        return cls(statuses, owners)

    def status_of(self, code: str) -> int | None:
        return self._statuses.get(code)

    def statuses(self) -> dict[str, int]:
        return dict(self._statuses)

    def validate(
        self,
        contract: Mapping[str, ContractErrorCode],
        legacy_codes: frozenset[str],
    ) -> None:
        """Fail when a registration disagrees with the contract registry."""
        for code in sorted(legacy_codes & contract.keys()):
            raise ErrorRegistryError(
                f"error code {code} is in the contract registry and in the legacy allowlist; "
                "remove it from the allowlist"
            )
        for code, contract_entry in sorted(contract.items()):
            if contract_entry.owner == COMMON_OWNER and self._owners.get(code) != COMMON_OWNER:
                raise ErrorRegistryError(
                    f"error code {code} is owned by {COMMON_OWNER} in the contract registry "
                    "and is missing from the framework error map"
                )
        for code, status in sorted(self._statuses.items()):
            owner = self._owners[code]
            contract_code = contract.get(code)
            if contract_code is None:
                if code in legacy_codes:
                    continue
                raise ErrorRegistryError(
                    f"error code {code} registered by {owner} is not in the contract registry"
                )
            expected_owner = (
                FRAMEWORK_EMITTED_MODULE_CODES.get(code, COMMON_OWNER)
                if owner == COMMON_OWNER
                else owner
            )
            if contract_code.owner != expected_owner:
                raise ErrorRegistryError(
                    f"error code {code} is registered by {owner}, "
                    f"the contract registry assigns it to {contract_code.owner}"
                )
            if contract_code.status != status:
                raise ErrorRegistryError(
                    f"error code {code} is registered by {owner} with status {status}, "
                    f"the contract registry says {contract_code.status}"
                )
