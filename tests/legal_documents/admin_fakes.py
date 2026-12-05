"""In-memory doubles of the staff lifecycle of legal document versions (stories 6-6 to 6-9)."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.audit import AuditAccessInput, AuditActionInput
from app.common.events.envelope import DomainEvent
from app.common.pagination.schemas import PaginationParams
from app.modules.legal_documents.domain.entities import (
    AdminTextRecord,
    AdminVersionDetailRecord,
    AdminVersionRecord,
)

NOW = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
DB_SESSION = cast(AsyncSession, object())
LANGUAGE_ORDER = {"kk": 0, "ru": 1, "en": 2}


def principal(role: StaffRole = StaffRole.ADMIN) -> StaffPrincipal:
    return StaffPrincipal(uuid4(), uuid4(), role, 1)


class Log:
    """The order of the writes of one use case run."""

    def __init__(self) -> None:
        self.steps: list[str] = []


class AuditSpy:
    def __init__(self, log: Log) -> None:
        self.actions: list[AuditActionInput] = []
        self._log = log

    async def record_action(self, session: AsyncSession, entry: AuditActionInput) -> UUID:
        self._log.steps.append("audit")
        self.actions.append(entry)
        return uuid4()

    async def record_access(self, session: AsyncSession, entry: AuditAccessInput) -> UUID:
        raise AssertionError("legal document reads are not access-logged")


class _CredentialsFake:
    async def get_staff_accounts(self, user_ids: Sequence[UUID]) -> dict[UUID, Any]:
        return {user_id: type("Account", (), {"is_emergency": False})() for user_id in user_ids}


def audit_context(spy: AuditSpy) -> AdminAuditContext:
    return AdminAuditContext(
        service=cast(Any, spy),
        session_maker=cast(Any, None),
        credentials=cast(Any, _CredentialsFake()),
    )


class UnitOfWorkSpy:
    def __init__(self, log: Log) -> None:
        self._log = log

    async def commit(self) -> None:
        self._log.steps.append("commit")

    async def rollback(self) -> None:
        self._log.steps.append("rollback")


class OutboxSpy:
    def __init__(self, log: Log) -> None:
        self.events: list[DomainEvent] = []
        self._log = log

    async def emit(self, event: DomainEvent) -> Any:
        self._log.steps.append(f"emit:{event.name}")
        self.events.append(event)


def make_version(
    document_type: str = "privacy_policy",
    version: str = "1.0",
    status: str = "effective",
    *,
    requires_reconsent: bool = False,
    effective_at: datetime | None = NOW,
) -> AdminVersionRecord:
    return AdminVersionRecord(
        id=uuid4(),
        document_type=document_type,
        version=version,
        status=status,
        requires_reconsent=requires_reconsent,
        languages=(),
        announced_at=None,
        effective_at=None if status == "draft" else effective_at,
        superseded_at=None,
        created_at=NOW,
    )


class AdminRepositoryFake:
    """Versions and texts in memory; every write is logged in order."""

    def __init__(self, log: Log, *versions: AdminVersionRecord) -> None:
        self.versions: dict[UUID, AdminVersionRecord] = {row.id: row for row in versions}
        self.texts: dict[UUID, dict[str, AdminTextRecord]] = {row.id: {} for row in versions}
        self.created_by: dict[UUID, UUID] = {}
        self.announced_by: dict[UUID, UUID] = {}
        self._log = log

    def add_text(self, version_id: UUID, language: str) -> None:
        self.texts[version_id][language] = AdminTextRecord(
            uuid4(), language, f"Title {language}", "Summary", "Body", language != "en", NOW
        )

    async def list_versions(
        self, *, document_type: str | None, status: str | None, params: PaginationParams
    ) -> tuple[list[AdminVersionRecord], int]:
        rows = [
            row
            for row in self.versions.values()
            if document_type in (None, row.document_type) and status in (None, row.status)
        ]
        return rows, len(rows)

    async def get_version(self, version_id: UUID) -> AdminVersionDetailRecord | None:
        row = self.versions.get(version_id)
        if row is None:
            return None
        texts = sorted(self.texts[version_id].values(), key=lambda t: LANGUAGE_ORDER[t.language])
        return AdminVersionDetailRecord(
            replace(row, languages=tuple(text.language for text in texts)), tuple(texts)
        )

    async def lock_document_type(self, document_type: str) -> None:
        self._log.steps.append(f"lock_type:{document_type}")

    async def list_version_numbers(self, document_type: str) -> list[str]:
        return [row.version for row in self.versions.values() if row.document_type == document_type]

    async def insert_draft(
        self,
        *,
        document_type: str,
        version: str,
        requires_reconsent: bool,
        created_by: UUID,
        created_at: datetime,
    ) -> UUID:
        self._log.steps.append("insert")
        row = replace(
            make_version(document_type, version, "draft", requires_reconsent=requires_reconsent),
            created_at=created_at,
        )
        self.versions[row.id] = row
        self.texts[row.id] = {}
        self.created_by[row.id] = created_by
        return row.id

    async def lock_version(self, version_id: UUID) -> AdminVersionRecord | None:
        self._log.steps.append("lock_version")
        detail = await self.get_version(version_id)
        return None if detail is None else detail.version

    async def upsert_text(
        self,
        version_id: UUID,
        *,
        language: str,
        title: str,
        summary: str,
        body: str,
        updated_at: datetime,
    ) -> None:
        self._log.steps.append(f"upsert:{language}")
        current = self.texts[version_id].get(language)
        self.texts[version_id][language] = AdminTextRecord(
            uuid4() if current is None else current.document_id,
            language,
            title,
            summary,
            body,
            language != "en",
            updated_at,
        )

    async def lock_live_versions(self, document_type: str) -> list[tuple[str, str]]:
        self._log.steps.append(f"lock_live:{document_type}")
        return [
            (row.status, row.version)
            for row in self.versions.values()
            if row.document_type == document_type and row.status in ("effective", "announced")
        ]

    async def announce(
        self,
        version_id: UUID,
        *,
        announced_at: datetime,
        announced_by: UUID,
        effective_at: datetime,
        requires_reconsent: bool,
    ) -> None:
        self._log.steps.append("announce")
        self.versions[version_id] = replace(
            self.versions[version_id],
            status="announced",
            announced_at=announced_at,
            effective_at=effective_at,
            requires_reconsent=requires_reconsent,
        )
        self.announced_by[version_id] = announced_by

    async def publish(self, version_id: UUID, *, effective_at: datetime) -> None:
        self._log.steps.append("publish")
        self.versions[version_id] = replace(
            self.versions[version_id], status="effective", effective_at=effective_at
        )
