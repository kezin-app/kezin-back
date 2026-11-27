import pytest

from app.modules.users.application.dto import DocumentTookEffect
from app.modules.users.application.mappers.document_took_effect_mapper import (
    parse_document_took_effect,
)


def test_the_v1_payload_is_read() -> None:
    payload = {
        "version_id": "0b0f6a6e-0c1d-4c47-9d0e-8f1c2a3b4c5d",
        "document_type": "consent_c5_marketing",
        "version": "1.1",
        "requires_reconsent": True,
        "effective_at": "2026-12-01T00:00:00+00:00",
        "superseded_version": "1.0",
    }

    assert parse_document_took_effect(payload) == DocumentTookEffect(
        document_type="consent_c5_marketing", version="1.1", requires_reconsent=True
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"document_type": "consent_c5_marketing", "version": "1.1"},
        {"document_type": "consent_c5_marketing", "version": 1.1, "requires_reconsent": True},
        {"document_type": "consent_c5_marketing", "version": "1.1", "requires_reconsent": "yes"},
        {"document_type": "consent_c5_marketing", "version": "1", "requires_reconsent": True},
        {"document_type": "consent_c5_marketing", "version": "1.1.0", "requires_reconsent": True},
        {"document_type": "consent_c5_marketing", "version": "v1.1", "requires_reconsent": True},
        {"document_type": "consent_c5_marketing", "version": " 1.1", "requires_reconsent": True},
    ],
)
def test_a_payload_without_the_v1_fields_is_refused(payload: dict[str, object]) -> None:
    with pytest.raises((KeyError, ValueError)):
        parse_document_took_effect(payload)
