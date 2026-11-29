"""`SqlAlchemyConsentRepository` over PostgreSQL: the newest consent record and acknowledgment
per type (users.md §2.2, §2.3)."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.users.domain.entities import Acknowledgment, ConsentRecord, DocumentVersion
from app.modules.users.domain.enums import AcknowledgmentType, ConsentType
from app.modules.users.infrastructure.persistence.sqlalchemy_consent_repository import (
    SqlAlchemyConsentRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAcknowledgmentModel,
    UserConsentRecordModel,
    UserModel,
)
from tests.integration_helpers import app_profile_fields

pytestmark = pytest.mark.integration

T0 = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)


def _documents(version: str, *types: str) -> list[dict[str, Any]]:
    return [{"document_type": type_, "version": version} for type_ in types]


def _acknowledgment(
    user_id: UUID, type_: str, documents: list[dict[str, Any]], at: datetime
) -> UserAcknowledgmentModel:
    return UserAcknowledgmentModel(
        id=uuid4(),
        user_id=user_id,
        type=type_,
        documents=documents,
        documents_key=",".join(f"{d['document_type']}:{d['version']}" for d in documents),
        accepted_at=at,
    )


def test_the_newest_consent_record_and_acknowledgment_per_type_are_returned(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    user_id = uuid4()
    c1_types = ("terms_of_service", "privacy_policy", "personal_data_consent")
    participant_types = ("terms_of_service", "community_rules")
    organizer_types = (*participant_types, "organizer_terms")

    async def scenario() -> tuple[Any, ...]:
        async with integration_session_maker() as session:
            session.add(UserModel(**app_profile_fields(), id=user_id, role="user", created_at=T0))
            await session.flush()
            for version, minutes in (("1.1", 10), ("1.0", 0)):
                session.add(
                    UserConsentRecordModel(
                        id=uuid4(),
                        user_id=user_id,
                        consent_type="c1",
                        granted=True,
                        documents=_documents(version, *c1_types),
                        method="registration",
                        recorded_at=T0 + timedelta(minutes=minutes),
                    )
                )
            session.add_all(
                [
                    _acknowledgment(
                        user_id, "participant", _documents("1.0", *participant_types), T0
                    ),
                    _acknowledgment(
                        user_id,
                        "participant",
                        _documents("1.1", *participant_types),
                        T0 + timedelta(days=1),
                    ),
                    _acknowledgment(
                        user_id,
                        "organizer",
                        _documents("1.0", *organizer_types),
                        T0 + timedelta(hours=1),
                    ),
                ]
            )
            await session.commit()
        async with integration_session_maker() as session:
            consents = SqlAlchemyConsentRepository(session)
            latest = await consents.get_latest_consent_records(user_id)
            return (
                latest.get(ConsentType.C1),
                latest.get(ConsentType.C5),
                dict(await consents.get_latest_acknowledgments(user_id)),
                dict(await consents.get_latest_acknowledgments(uuid4())),
            )

    c1, c5, acknowledgments, unknown = asyncio.run(scenario())

    assert isinstance(c1, ConsentRecord)
    assert c1.recorded_at == T0 + timedelta(minutes=10)
    assert {document.version for document in c1.documents} == {"1.1"}
    assert c5 is None
    assert acknowledgments == {
        AcknowledgmentType.PARTICIPANT: Acknowledgment(
            type=AcknowledgmentType.PARTICIPANT,
            documents=tuple(
                DocumentVersion(document_type=type_, version="1.1") for type_ in participant_types
            ),
            accepted_at=T0 + timedelta(days=1),
        ),
        AcknowledgmentType.ORGANIZER: Acknowledgment(
            type=AcknowledgmentType.ORGANIZER,
            documents=tuple(
                DocumentVersion(document_type=type_, version="1.0") for type_ in organizer_types
            ),
            accepted_at=T0 + timedelta(hours=1),
        ),
    }
    assert unknown == {}
