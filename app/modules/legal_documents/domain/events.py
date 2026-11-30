from datetime import datetime

from app.common.contracts.legal_documents import DOCUMENT_TOOK_EFFECT, DOCUMENT_TOOK_EFFECT_VERSION
from app.common.events.envelope import DomainEvent
from app.modules.legal_documents.domain.entities import VersionRow


def document_took_effect_event(
    version: VersionRow, *, effective_at: datetime, superseded_version: str | None
) -> DomainEvent:
    """`legal_documents.document.took_effect` v1: a version became effective (BRQ-14 4.6;
    BRQ-10 A8). Users closes granted C5 consents when `requires_reconsent` is set."""
    return DomainEvent(
        name=DOCUMENT_TOOK_EFFECT,
        version=DOCUMENT_TOOK_EFFECT_VERSION,
        aggregate_id=version.id,
        payload={
            "version_id": version.id,
            "document_type": version.document_type,
            "version": version.version,
            "requires_reconsent": version.requires_reconsent,
            "effective_at": effective_at,
            "superseded_version": superseded_version,
        },
    )
