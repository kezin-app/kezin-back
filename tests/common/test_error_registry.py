import importlib
import json
from pathlib import Path

import pytest

from app.common.exceptions.registry import (
    FRAMEWORK_EMITTED_MODULE_CODES,
    FRAMEWORK_ERROR_STATUS,
    FRAMEWORK_HTTP_STATUS_CODES,
    ContractErrorCode,
    ErrorRegistry,
    ErrorRegistryError,
)
from app.common.localization.service import SUPPORTED_LOCALES
from app.core import error_registry
from app.core.error_registry import (
    LEGACY_TEMPLATE_CODES,
    MODULE_ERROR_STATUS,
    build_error_registry,
    load_contract_error_registry,
)
from app.main import create_app

BACKEND_ROOT = Path(__file__).resolve().parents[2]
MODULES_DIR = BACKEND_ROOT / "app" / "modules"
TRANSLATIONS_DIR = BACKEND_ROOT / "app" / "common" / "localization" / "translations"
LEGACY_CODE_STATUS = {
    "auth": {
        "INVALID_CREDENTIALS": 400,
        "INVALID_LOGIN_REQUEST": 400,
        "INVALID_OTP": 400,
        "INVALID_REFRESH_TOKEN": 401,
        "LOGIN_REQUEST_ALREADY_USED": 410,
        "OTP_EXPIRED": 410,
        "OTP_RECIPIENT_REJECTED": 422,
        "SESSION_ALREADY_REVOKED": 401,
        "TOO_MANY_ATTEMPTS": 429,
    },
    "users": {
        "INVALID_AVATAR_UPLOAD": 400,
        "INVALID_USER_STATUS_TRANSITION": 400,
        "USER_PREFERENCES_ALREADY_EXISTS": 409,
        "USER_PREFERENCES_NOT_FOUND": 404,
        "USER_PROFILE_ALREADY_EXISTS": 409,
        "USER_PROFILE_NOT_FOUND": 404,
    },
}
FORBIDDEN_WORDS = ("проверено", "безопасно", "checked")


def _contract(**codes: tuple[int, str]) -> dict[str, ContractErrorCode]:
    contract = {
        code: ContractErrorCode(
            status=status,
            owner=FRAMEWORK_EMITTED_MODULE_CODES.get(code, "common"),
        )
        for code, status in FRAMEWORK_ERROR_STATUS.items()
    }
    contract.update(
        {
            code: ContractErrorCode(status=status, owner=owner)
            for code, (status, owner) in codes.items()
        }
    )
    return contract


def _translations(locale: str) -> dict[str, str]:
    return json.loads((TRANSLATIONS_DIR / f"{locale}.json").read_text(encoding="utf-8"))


def test_merged_registry_matches_the_contract_registry() -> None:
    contract = load_contract_error_registry()
    statuses = build_error_registry().statuses()

    non_legacy = {
        code: status for code, status in statuses.items() if code not in LEGACY_TEMPLATE_CODES
    }
    assert non_legacy
    assert {code: contract[code].status for code in non_legacy} == non_legacy
    common_owned = {code for code, entry in contract.items() if entry.owner == "common"}
    assert common_owned == set(FRAMEWORK_ERROR_STATUS) - set(FRAMEWORK_EMITTED_MODULE_CODES)
    assert common_owned <= set(statuses)


def test_framework_emits_exactly_the_two_account_codes_of_the_auth_module() -> None:
    contract = load_contract_error_registry()

    assert dict(FRAMEWORK_EMITTED_MODULE_CODES) == {
        "ACCOUNT_BANNED": "auth",
        "ACCOUNT_SUSPENDED": "auth",
    }
    for code, owner in FRAMEWORK_EMITTED_MODULE_CODES.items():
        assert contract[code] == ContractErrorCode(status=403, owner=owner)
        assert FRAMEWORK_ERROR_STATUS[code] == 403
        assert code not in MODULE_ERROR_STATUS[owner]


def test_owner_module_cannot_register_an_account_code_the_framework_emits() -> None:
    with pytest.raises(ErrorRegistryError, match="ACCOUNT_SUSPENDED.*common.*auth"):
        ErrorRegistry.merge({"auth": {"ACCOUNT_SUSPENDED": 403}})


def test_framework_code_owned_by_a_module_outside_the_exception_fails() -> None:
    with pytest.raises(ErrorRegistryError, match="FORBIDDEN.*common.*auth"):
        build_error_registry(
            {},
            contract=_contract(FORBIDDEN=(403, "auth")),
            legacy_codes=frozenset(),
        )


def test_framework_emitted_account_code_with_another_contract_owner_fails() -> None:
    with pytest.raises(ErrorRegistryError, match="ACCOUNT_BANNED.*common.*users"):
        build_error_registry(
            {},
            contract=_contract(ACCOUNT_BANNED=(403, "users")),
            legacy_codes=frozenset(),
        )


def test_module_codes_registered_from_the_contract_keep_their_owner() -> None:
    contract = load_contract_error_registry()

    for module, error_status in MODULE_ERROR_STATUS.items():
        for code in error_status.keys() - LEGACY_TEMPLATE_CODES:
            assert contract[code].owner == module


def test_legacy_allowlist_holds_only_registered_codes_outside_the_contract() -> None:
    contract = load_contract_error_registry()
    registered = set(build_error_registry().statuses())

    assert LEGACY_TEMPLATE_CODES <= registered
    assert LEGACY_TEMPLATE_CODES.isdisjoint(contract)


def test_every_module_error_map_is_composed() -> None:
    discovered = sorted(path.parents[1].name for path in MODULES_DIR.glob("*/api/errors.py"))

    assert discovered
    assert sorted(MODULE_ERROR_STATUS) == discovered
    for module in discovered:
        declared = importlib.import_module(f"app.modules.{module}.api.errors").ERROR_STATUS
        assert MODULE_ERROR_STATUS[module] is declared


def test_every_module_with_a_router_declares_an_error_map() -> None:
    with_router = sorted(path.parents[1].name for path in MODULES_DIR.glob("*/api/router.py"))

    assert with_router == sorted(MODULE_ERROR_STATUS)


def test_legacy_template_codes_keep_the_statuses_of_the_template() -> None:
    pinned = {code for statuses in LEGACY_CODE_STATUS.values() for code in statuses}

    assert pinned == LEGACY_TEMPLATE_CODES
    for module, statuses in LEGACY_CODE_STATUS.items():
        for code, status in statuses.items():
            assert MODULE_ERROR_STATUS[module][code] == status, code


def test_framework_http_status_map_agrees_with_the_registry() -> None:
    registry = build_error_registry()

    for http_status, code in FRAMEWORK_HTTP_STATUS_CODES.items():
        expected = 422 if http_status == 400 else http_status
        assert registry.status_of(code) == expected


def test_duplicate_code_across_modules_fails_and_names_the_code() -> None:
    with pytest.raises(ErrorRegistryError, match="EVENT_FULL.*events.*plans"):
        ErrorRegistry.merge({"events": {"EVENT_FULL": 409}, "plans": {"EVENT_FULL": 409}})


def test_module_cannot_register_a_framework_code() -> None:
    with pytest.raises(ErrorRegistryError, match="FORBIDDEN.*common.*auth"):
        ErrorRegistry.merge({"auth": {"FORBIDDEN": 403}})


def test_module_map_cannot_claim_the_common_owner() -> None:
    with pytest.raises(ErrorRegistryError, match="common"):
        ErrorRegistry.merge({"common": {"EVENT_FULL": 409}})


def test_status_that_differs_from_the_contract_fails_and_names_the_code() -> None:
    with pytest.raises(ErrorRegistryError, match="EVENT_FULL.*400.*409"):
        build_error_registry(
            {"events": {"EVENT_FULL": 400}},
            contract=_contract(EVENT_FULL=(409, "events")),
            legacy_codes=frozenset(),
        )


def test_module_registering_a_code_of_another_owner_fails_and_names_both() -> None:
    with pytest.raises(ErrorRegistryError, match="EVENT_FULL.*plans.*events"):
        build_error_registry(
            {"plans": {"EVENT_FULL": 409}},
            contract=_contract(EVENT_FULL=(409, "events")),
            legacy_codes=frozenset(),
        )


def test_common_owned_contract_code_missing_from_the_framework_map_fails() -> None:
    with pytest.raises(ErrorRegistryError, match="NEW_FRAMEWORK_CODE.*framework error map"):
        build_error_registry(
            {},
            contract=_contract(NEW_FRAMEWORK_CODE=(400, "common")),
            legacy_codes=frozenset(),
        )


def test_common_owned_contract_code_registered_by_a_module_fails() -> None:
    with pytest.raises(ErrorRegistryError, match="NEW_FRAMEWORK_CODE"):
        build_error_registry(
            {"events": {"NEW_FRAMEWORK_CODE": 400}},
            contract=_contract(NEW_FRAMEWORK_CODE=(400, "common")),
            legacy_codes=frozenset(),
        )


@pytest.mark.parametrize("status", [200, 399, 600, 0, -404, "404", 404.0, True, None])
def test_status_outside_the_error_range_fails_even_for_a_legacy_code(status: object) -> None:
    with pytest.raises(ErrorRegistryError, match="OLD_CODE"):
        build_error_registry(
            {"events": {"OLD_CODE": status}},  # type: ignore[dict-item]
            contract=_contract(),
            legacy_codes=frozenset({"OLD_CODE"}),
        )


def test_code_outside_the_contract_and_the_allowlist_fails_and_names_the_code() -> None:
    with pytest.raises(ErrorRegistryError, match="SOMETHING_NEW"):
        build_error_registry(
            {"events": {"SOMETHING_NEW": 409}},
            contract=_contract(),
            legacy_codes=frozenset(),
        )


def test_code_in_both_the_contract_and_the_allowlist_fails_and_names_the_code() -> None:
    with pytest.raises(ErrorRegistryError, match="EVENT_FULL"):
        build_error_registry(
            {"events": {"EVENT_FULL": 409}},
            contract=_contract(EVENT_FULL=(409, "events")),
            legacy_codes=frozenset({"EVENT_FULL"}),
        )


def test_legacy_code_outside_the_contract_is_accepted() -> None:
    registry = build_error_registry(
        {"events": {"OLD_CODE": 400}},
        contract=_contract(),
        legacy_codes=frozenset({"OLD_CODE"}),
    )

    assert registry.status_of("OLD_CODE") == 400
    assert registry.status_of("SOMETHING_NEW") is None


def test_unreadable_contract_registry_fails(tmp_path: Path) -> None:
    broken = tmp_path / "error-registry.json"
    broken.write_text('{"EVENT_FULL": {"owner": "events"}}', encoding="utf-8")

    with pytest.raises(ErrorRegistryError, match="error-registry.json"):
        load_contract_error_registry(broken)
    with pytest.raises(ErrorRegistryError, match="missing.json"):
        load_contract_error_registry(tmp_path / "missing.json")


@pytest.mark.parametrize(
    ("module_maps", "named_code"),
    [
        (
            {"auth": {"SESSION_NOT_FOUND": 404}, "users": {"SESSION_NOT_FOUND": 404}},
            "SESSION_NOT_FOUND",
        ),
        ({"users": {"USER_NOT_FOUND": 400}}, "USER_NOT_FOUND"),
        ({"users": {"SOMETHING_NEW": 409}}, "SOMETHING_NEW"),
    ],
)
def test_application_does_not_start_with_a_registry_defect(
    monkeypatch: pytest.MonkeyPatch,
    module_maps: dict[str, dict[str, int]],
    named_code: str,
) -> None:
    monkeypatch.setattr(error_registry, "MODULE_ERROR_STATUS", module_maps)

    with pytest.raises(ErrorRegistryError, match=named_code):
        create_app()


def test_every_registered_code_has_a_message_in_every_locale() -> None:
    message_keys = {code.lower() for code in build_error_registry().statuses()}

    for locale in sorted(SUPPORTED_LOCALES):
        translations = _translations(locale)
        assert message_keys <= set(translations), locale
        assert all(translations[key].strip() for key in message_keys), locale


def test_translation_catalogs_share_keys_and_avoid_forbidden_words() -> None:
    catalogs = {locale: _translations(locale) for locale in sorted(SUPPORTED_LOCALES)}

    assert len({frozenset(catalog) for catalog in catalogs.values()}) == 1
    for locale, catalog in catalogs.items():
        for key, text in catalog.items():
            assert not any(word in text.casefold() for word in FORBIDDEN_WORDS), (locale, key)
