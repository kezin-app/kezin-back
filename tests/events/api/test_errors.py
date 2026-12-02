"""Error codes of the events module (`events.md` §8) against the contract registry."""

import json
from pathlib import Path

from app.common.responses.error_response import ErrorDetails
from app.core.error_registry import build_error_registry
from app.modules.events.api.errors import ERROR_STATUS

REGISTRY_PATH = Path(__file__).resolve().parents[3] / "docs" / "api" / "error-registry.json"

# Codes of `events.md` §8 whose owner is not events: raised here, registered by their owners.
CODES_OF_OTHER_OWNERS = {
    "RATE_LIMITED",
    "DEPENDENCY_UNAVAILABLE",
    "VALIDATION_FAILED",
    "INVALID_SORT_KEY",
    "ACCOUNT_SUSPENDED",
    "PHONE_VERIFICATION_REQUIRED",
    "CITY_INVALID",
}


def test_every_code_the_contract_assigns_to_events_is_mapped_to_its_status() -> None:
    contract = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    owned = {
        code: entry["status"] for code, entry in contract.items() if entry["owner"] == "events"
    }

    assert ERROR_STATUS == owned
    assert len(ERROR_STATUS) == 26


def test_the_codes_of_other_owners_are_reachable_through_the_registry() -> None:
    statuses = build_error_registry().statuses()

    assert CODES_OF_OTHER_OWNERS <= statuses.keys()
    assert CODES_OF_OTHER_OWNERS.isdisjoint(ERROR_STATUS)
    assert ERROR_STATUS.items() <= statuses.items()


def test_error_details_carry_the_context_fields_events_needs() -> None:
    fields = ErrorDetails.model_fields

    assert {"appeal_case_id", "rule_reference", "joined_count"} <= fields.keys()
    assert "blocked_until" in fields and "retry_at" in fields
