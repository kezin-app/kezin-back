import pytest

from app.modules.users.domain.entities import DocumentVersion
from app.modules.users.domain.rules.legal_document_versions import (
    is_older_version,
    parse_version,
    pending_c1_document_types,
)

C1_RECORD = (
    DocumentVersion(document_type="terms_of_service", version="1.0"),
    DocumentVersion(document_type="privacy_policy", version="1.9"),
    DocumentVersion(document_type="personal_data_consent", version="2.0"),
)


def test_versions_compare_numerically_not_as_text() -> None:
    assert parse_version("1.10") == (1, 10)
    assert is_older_version("1.9", "1.10")
    assert not is_older_version("1.10", "1.9")
    assert not is_older_version("2.0", "2.0")
    assert is_older_version("1.99", "2.0")


def test_nothing_is_pending_without_baselines() -> None:
    assert pending_c1_document_types(C1_RECORD, {}) == ()
    assert pending_c1_document_types(None, {}) == ()


@pytest.mark.parametrize(
    ("baselines", "expected"),
    [
        ({"terms_of_service": "1.0"}, ()),
        ({"terms_of_service": "1.1"}, ("terms_of_service",)),
        ({"privacy_policy": "1.10"}, ("privacy_policy",)),
        ({"personal_data_consent": "1.5"}, ()),
        (
            {"personal_data_consent": "2.1", "terms_of_service": "3.0"},
            ("terms_of_service", "personal_data_consent"),
        ),
        ({"community_rules": "9.0", "consent_c5_marketing": "9.0"}, ()),
    ],
)
def test_a_c1_type_is_pending_when_its_baseline_is_newer_than_the_latest_record(
    baselines: dict[str, str], expected: tuple[str, ...]
) -> None:
    assert pending_c1_document_types(C1_RECORD, baselines) == expected


def test_a_type_missing_from_the_record_is_pending_once_it_has_a_baseline() -> None:
    record = C1_RECORD[:1]

    assert pending_c1_document_types(record, {"privacy_policy": "1.0"}) == ("privacy_policy",)
    assert pending_c1_document_types(None, {"terms_of_service": "1.0"}) == ("terms_of_service",)
