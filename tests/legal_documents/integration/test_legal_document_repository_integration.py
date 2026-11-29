"""The legal_documents repository and reader over PostgreSQL (retro P2). The seeded first versions
stay; a test that adds a row deletes it again."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.legal_documents.infrastructure.persistence.sqlalchemy_models import (
    LegalDocumentTextModel,
    LegalDocumentVersionModel,
)
from app.modules.legal_documents.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyLegalDocumentRepository,
)
from app.modules.legal_documents.public.legal_document_version_reader import (
    LegalDocumentsVersionReader,
)
from tests.integration_helpers import run_db_operation

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("integration_session_maker")]

NOW = datetime(2026, 12, 1, tzinfo=UTC)


async def _version(
    session: AsyncSession,
    document_type: str,
    version: str,
    status: str,
    *,
    reconsent: bool = False,
    languages: tuple[str, ...] = ("ru",),
) -> UUID:
    row = LegalDocumentVersionModel(
        id=uuid4(),
        document_type=document_type,
        version=version,
        status=status,
        requires_reconsent=reconsent,
        effective_at=None if status == "draft" else NOW,
        created_by=uuid4(),
    )
    session.add(row)
    await session.flush()
    for language in languages:
        session.add(
            LegalDocumentTextModel(
                id=uuid4(),
                version_id=row.id,
                language=language,
                title=f"{version} {language}",
                summary="s",
                body="b",
            )
        )
    await session.flush()
    return row.id


@asynccontextmanager
async def _scratch(session: AsyncSession) -> AsyncIterator[list[UUID]]:
    """Version ids a test created; their rows are deleted again at the end."""
    created: list[UUID] = []
    try:
        yield created
    finally:
        await session.rollback()
        await session.execute(
            delete(LegalDocumentTextModel).where(LegalDocumentTextModel.version_id.in_(created))
        )
        await session.execute(
            delete(LegalDocumentVersionModel).where(LegalDocumentVersionModel.id.in_(created))
        )
        await session.commit()


def _run(test: Callable[[AsyncSession], Awaitable[None]]) -> None:
    run_db_operation(test)


def test_the_seeded_effective_version_is_listed_with_the_requested_language_or_ru() -> None:
    async def scenario(session: AsyncSession) -> None:
        records = await SqlAlchemyLegalDocumentRepository(session).list_current(
            ["terms_of_service", "moderation_policy"], "kk"
        )

        assert set(records) == {"terms_of_service", "moderation_policy"}
        assert records["terms_of_service"].version == "1.0"
        assert records["terms_of_service"].requires_reconsent is False

    _run(scenario)


def test_a_missing_language_falls_back_to_ru_and_a_present_one_wins() -> None:
    async def scenario(session: AsyncSession) -> None:
        try:
            repository = SqlAlchemyLegalDocumentRepository(session)
            with_en = await repository.list_current(["community_rules"], "en")
            await session.execute(
                delete(LegalDocumentTextModel).where(
                    LegalDocumentTextModel.language == "en",
                    LegalDocumentTextModel.version_id
                    == select(LegalDocumentVersionModel.id)
                    .where(LegalDocumentVersionModel.document_type == "community_rules")
                    .scalar_subquery(),
                )
            )
            without_en = await repository.list_current(["community_rules"], "en")
            russian = await repository.list_current(["community_rules"], "ru")

            assert with_en["community_rules"].text_id != russian["community_rules"].text_id
            assert without_en["community_rules"].text_id == russian["community_rules"].text_id
        finally:
            await session.rollback()

    _run(scenario)


def test_reconsent_versions_list_effective_and_superseded_rows_only() -> None:
    async def scenario(session: AsyncSession) -> None:
        async with _scratch(session) as created:
            created.append(
                await _version(session, "organizer_terms", "1.1", "superseded", reconsent=True)
            )
            created.append(
                await _version(session, "organizer_terms", "1.2", "announced", reconsent=True)
            )
            created.append(
                await _version(session, "organizer_terms", "1.3", "draft", reconsent=True)
            )
            await session.commit()
            repository = SqlAlchemyLegalDocumentRepository(session)

            found = await repository.list_reconsent_versions(["organizer_terms", "privacy_policy"])
            reader = LegalDocumentsVersionReader(repository)

            assert dict(found) == {"organizer_terms": ["1.1"]}
            assert await reader.get_reconsent_baselines(["organizer_terms"]) == {
                "organizer_terms": "1.1"
            }

    _run(scenario)


def test_the_effective_version_and_is_current() -> None:
    async def scenario(session: AsyncSession) -> None:
        repository = SqlAlchemyLegalDocumentRepository(session)
        reader = LegalDocumentsVersionReader(repository)

        assert await repository.get_effective_version("privacy_policy") == "1.0"
        assert await reader.is_current("privacy_policy", "1.0") is True
        assert await reader.is_current("privacy_policy", "1.1") is False

    _run(scenario)
