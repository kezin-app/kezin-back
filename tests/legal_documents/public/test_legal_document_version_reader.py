import asyncio
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.exc import OperationalError

from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.modules.legal_documents.domain.entities import CurrentVersionRecord
from app.modules.legal_documents.public.legal_document_version_reader import (
    LegalDocumentsVersionReader,
)

NOW = datetime(2026, 11, 1, tzinfo=UTC)


def _record(
    document_type: str, version: str = "1.0", reconsent: bool = False
) -> CurrentVersionRecord:
    return CurrentVersionRecord(
        document_type, version, NOW, reconsent, uuid4(), f"{document_type} title"
    )


class RepositoryFake:
    def __init__(
        self,
        current: Mapping[str, CurrentVersionRecord] | None = None,
        reconsent: Mapping[str, list[str]] | None = None,
        fail: bool = False,
    ) -> None:
        self._current = dict(current or {})
        self._reconsent = dict(reconsent or {})
        self._fail = fail

    async def list_current(
        self, document_types: Collection[str], language: str
    ) -> Mapping[str, CurrentVersionRecord]:
        self._maybe_fail()
        return {key: value for key, value in self._current.items() if key in document_types}

    async def list_reconsent_versions(
        self, document_types: Collection[str]
    ) -> Mapping[str, list[str]]:
        self._maybe_fail()
        return {key: value for key, value in self._reconsent.items() if key in document_types}

    async def get_effective_version(self, document_type: str) -> str | None:
        self._maybe_fail()
        record = self._current.get(document_type)
        return None if record is None else record.version

    def _maybe_fail(self) -> None:
        if self._fail:
            raise OperationalError("select", {}, Exception("synthetic outage"))


def test_current_versions_are_keyed_by_type() -> None:
    privacy = _record("privacy_policy", "1.2", True)
    reader = LegalDocumentsVersionReader(RepositoryFake({"privacy_policy": privacy}))

    versions = asyncio.run(reader.get_current_versions(["privacy_policy"], "kk"))

    assert versions["privacy_policy"].document_id == privacy.text_id
    assert (versions["privacy_policy"].version, versions["privacy_policy"].requires_reconsent) == (
        "1.2",
        True,
    )
    assert versions["privacy_policy"].title == "privacy_policy title"


def test_one_current_version_and_a_type_without_a_published_version_fails_typed() -> None:
    reader = LegalDocumentsVersionReader(
        RepositoryFake({"privacy_policy": _record("privacy_policy")})
    )

    assert asyncio.run(reader.get_current_version("privacy_policy")).version == "1.0"
    with pytest.raises(InvalidDependencyStateError):
        asyncio.run(reader.get_current_version("community_rules"))


def test_the_baseline_is_the_numerically_highest_reconsent_version() -> None:
    reader = LegalDocumentsVersionReader(
        RepositoryFake(reconsent={"privacy_policy": ["1.9", "1.10", "1.2"], "community_rules": []})
    )

    baselines = asyncio.run(reader.get_reconsent_baselines(["privacy_policy", "community_rules"]))

    assert baselines == {"privacy_policy": "1.10"}


def test_only_the_effective_version_is_current() -> None:
    reader = LegalDocumentsVersionReader(
        RepositoryFake({"privacy_policy": _record("privacy_policy", "1.1")})
    )

    assert asyncio.run(reader.is_current("privacy_policy", "1.1")) is True
    assert asyncio.run(reader.is_current("privacy_policy", "1.0")) is False
    assert asyncio.run(reader.is_current("terms_of_service", "1.0")) is False
    assert asyncio.run(reader.is_current("unknown", "1.0")) is False  # type: ignore[arg-type]


def test_a_database_failure_fails_closed() -> None:
    reader = LegalDocumentsVersionReader(RepositoryFake(fail=True))

    for call in (
        reader.get_current_version("privacy_policy"),
        reader.get_reconsent_baselines(["privacy_policy"]),
        reader.is_current("privacy_policy", "1.0"),
    ):
        with pytest.raises(DependencyUnavailableError):
            asyncio.run(call)


def test_a_missing_organizer_terms_version_is_a_503_not_a_lookup_error() -> None:
    reader = LegalDocumentsVersionReader(
        RepositoryFake({"privacy_policy": _record("privacy_policy")})
    )

    with pytest.raises(InvalidDependencyStateError) as raised:
        asyncio.run(reader.get_current_versions(["privacy_policy", "organizer_terms"], "ru"))

    assert raised.value.dependency == "legal_documents"
    assert raised.value.code == "DEPENDENCY_UNAVAILABLE"
