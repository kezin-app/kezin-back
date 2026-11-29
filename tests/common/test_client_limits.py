from dataclasses import fields
from pathlib import Path

import yaml

from app.common.client_limits import CLIENT_LIMITS, ClientLimits
from app.common.responses.person_ref import MediaImage, PersonRef
from app.modules.auth.domain.rules.otp import OTP_CODE_LENGTH, OTP_RESEND_INTERVAL, OTP_TTL
from app.modules.users.api.schemas import UserRegistrationRequest
from app.modules.users.domain.rules.age import MINIMUM_AGE_YEARS
from app.modules.users.domain.rules.data_export import EXPORT_LINK_LIFETIME

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_the_constants_match_the_enforcing_modules() -> None:
    assert CLIENT_LIMITS.otp_code_length == OTP_CODE_LENGTH
    assert CLIENT_LIMITS.otp_code_ttl_seconds == OTP_TTL.total_seconds()
    assert CLIENT_LIMITS.otp_resend_seconds == OTP_RESEND_INTERVAL.total_seconds()
    assert CLIENT_LIMITS.minimum_age_years == MINIMUM_AGE_YEARS
    assert CLIENT_LIMITS.data_export_link_days == EXPORT_LINK_LIFETIME.days


def test_the_display_name_bounds_match_the_request_and_person_schemas() -> None:
    schema = UserRegistrationRequest.model_json_schema()["properties"]["display_name"]
    person = PersonRef.model_json_schema()["properties"]["display_name"]

    assert schema["minLength"] == CLIENT_LIMITS.display_name_min_length
    assert schema["maxLength"] == CLIENT_LIMITS.display_name_max_length
    assert person["maxLength"] == CLIENT_LIMITS.display_name_max_length


def test_the_alt_text_bound_matches_the_media_image_schema() -> None:
    alt_text = MediaImage.model_json_schema()["properties"]["alt_text"]["anyOf"][0]

    assert alt_text["maxLength"] == CLIENT_LIMITS.alt_text_max_length


def test_minimum_age_is_a_constant_without_a_database_path() -> None:
    assert CLIENT_LIMITS.minimum_age_years == 18
    assert "minimum_age" not in Path(
        PROJECT_ROOT / "migrations" / "versions" / "0018_app_configs_seed.py"
    ).read_text(encoding="utf-8")


def test_every_contract_limit_has_one_constant_and_no_other() -> None:
    contract = yaml.safe_load((PROJECT_ROOT / "docs" / "api" / "openapi.yaml").read_text("utf-8"))
    limits = contract["components"]["schemas"]["AppConfigLimits"]

    assert {field.name for field in fields(ClientLimits)} == set(limits["required"])
    assert set(limits["properties"]) == set(limits["required"])


def test_the_constants_are_frozen_and_tuple_valued() -> None:
    assert isinstance(CLIENT_LIMITS.image_content_types, tuple)
    assert CLIENT_LIMITS.image_content_types == ("image/jpeg", "image/png", "image/heic")
