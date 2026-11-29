"""legal_documents first-version seed

Story 6-1: version `1.0` of each of the 8 document types, effective since 2026-11-01 00:00
Asia/Almaty with no re-consent (D-E6-4), and one text row per file of `seed/legal_documents`.
`created_by` is the nil UUID, meaning "system seed" (D-E6-2). Ids are uuid5 values, so a rerun
changes nothing (`ON CONFLICT DO NOTHING`). The downgrade deletes the seeded rows only.

Revision ID: 0020_legal_documents_seed
Revises: 0019_legal_documents_schema
Create Date: 2026-11-29 14:01:00.000000
"""

from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import insert

revision: str = "0020_legal_documents_seed"
down_revision: str | Sequence[str] | None = "0019_legal_documents_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SEED_DIR = Path(__file__).resolve().parents[2] / "seed" / "legal_documents"
_DOCUMENT_TYPES = (
    "terms_of_service",
    "privacy_policy",
    "personal_data_consent",
    "consent_c2_location",
    "consent_c5_marketing",
    "community_rules",
    "organizer_terms",
    "moderation_policy",
)
_LANGUAGES = ("kk", "ru", "en")
_VERSION = "1.0"
_EFFECTIVE_AT = datetime(2026, 11, 1, tzinfo=timezone(timedelta(hours=5)))
_SYSTEM_SEED = UUID(int=0)
_PLACEHOLDER = "<!-- PLACEHOLDER -->"

_versions = sa.table(
    "legal_document_versions",
    sa.column("id"),
    sa.column("document_type"),
    sa.column("version"),
    sa.column("status"),
    sa.column("requires_reconsent"),
    sa.column("effective_at"),
    sa.column("created_by"),
)
_texts = sa.table(
    "legal_document_texts",
    sa.column("id"),
    sa.column("version_id"),
    sa.column("language"),
    sa.column("title"),
    sa.column("summary"),
    sa.column("body"),
)


def _version_id(document_type: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"kezin:legal:{document_type}:{_VERSION}")


def _text_id(document_type: str, language: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"kezin:legal:{document_type}:{_VERSION}:{language}")


def _parse(path: Path) -> tuple[str, str, str]:
    """title, summary and body of a seed file (format in seed/legal_documents/README.md)."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if lines and lines[0].strip() == _PLACEHOLDER:
        lines = lines[1:]
    end = next(index for index in range(1, len(lines)) if lines[index].strip() == "---")
    fields = {
        key.strip(): value.strip()
        for key, _, value in (line.partition(":") for line in lines[1:end])
    }
    return fields["title"], fields["summary"], "\n".join(lines[end + 1 :]).strip()


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        insert(_versions)
        .values(
            [
                {
                    "id": _version_id(document_type),
                    "document_type": document_type,
                    "version": _VERSION,
                    "status": "effective",
                    "requires_reconsent": False,
                    "effective_at": _EFFECTIVE_AT,
                    "created_by": _SYSTEM_SEED,
                }
                for document_type in _DOCUMENT_TYPES
            ]
        )
        .on_conflict_do_nothing()
    )
    text_rows = []
    for document_type in _DOCUMENT_TYPES:
        for language in _LANGUAGES:
            path = _SEED_DIR / f"{document_type}.{language}.md"
            if not path.is_file():
                continue
            title, summary, body = _parse(path)
            text_rows.append(
                {
                    "id": _text_id(document_type, language),
                    "version_id": _version_id(document_type),
                    "language": language,
                    "title": title,
                    "summary": summary,
                    "body": body,
                }
            )
    if text_rows:
        bind.execute(insert(_texts).values(text_rows).on_conflict_do_nothing())


def downgrade() -> None:
    bind = op.get_bind()
    version_ids = [_version_id(document_type) for document_type in _DOCUMENT_TYPES]
    bind.execute(sa.delete(_texts).where(_texts.c.version_id.in_(version_ids)))
    bind.execute(sa.delete(_versions).where(_versions.c.id.in_(version_ids)))
