import asyncio
from datetime import UTC, datetime
from typing import get_args
from uuid import NAMESPACE_URL, uuid5

import pytest

from app.common.contracts.legal_documents import LegalDocumentType, LegalDocumentVersion
from app.modules.users.infrastructure.integrations.static_legal_document_version_reader import (
    StaticLegalDocumentVersionReader,
)

READER = StaticLegalDocumentVersionReader()


@pytest.mark.parametrize(("version", "is_current"), [("1.0", True), ("1.1", False), ("", False)])
def test_only_version_1_0_is_current(version: str, is_current: bool) -> None:
    assert asyncio.run(READER.is_current("privacy_policy", version)) is is_current


def test_an_unknown_document_type_is_never_current() -> None:
    assert asyncio.run(READER.is_current("unknown_document", "1.0")) is False  # type: ignore[arg-type]


def test_the_current_version_of_a_type() -> None:
    version = asyncio.run(READER.get_current_version("terms_of_service", "kk"))

    assert version == LegalDocumentVersion(
        document_id=uuid5(NAMESPACE_URL, "kezin:legal:terms_of_service:1.0"),
        document_type="terms_of_service",
        version="1.0",
        effective_at=datetime(2026, 10, 31, 19, 0, tzinfo=UTC),
        requires_reconsent=False,
        title="terms_of_service",
    )


def test_current_versions_cover_every_requested_type() -> None:
    document_types = get_args(LegalDocumentType)

    versions = asyncio.run(READER.get_current_versions(document_types, "ru"))

    assert set(versions) == set(document_types)
    assert {version.version for version in versions.values()} == {"1.0"}


def test_no_type_requires_reconsent_so_there_are_no_baselines() -> None:
    assert asyncio.run(READER.get_reconsent_baselines(get_args(LegalDocumentType))) == {}
