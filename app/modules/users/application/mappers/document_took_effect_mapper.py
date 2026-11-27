"""The fields users reads from `legal_documents.document.took_effect` v1 (`_events.md`;
users.md §6.2). Payload values arrive as JSON."""

import re
from collections.abc import Mapping
from typing import Any, Final

from app.modules.users.application.dto import DocumentTookEffect

_VERSION_PATTERN: Final = re.compile(r"\d+\.\d+")


def parse_document_took_effect(payload: Mapping[str, Any]) -> DocumentTookEffect:
    """Raises `KeyError` or `ValueError` for a payload without the v1 fields; the delivery is
    then retried and dead-lettered, never applied half."""
    document_type = payload["document_type"]
    version = payload["version"]
    requires_reconsent = payload["requires_reconsent"]
    if not isinstance(document_type, str) or not isinstance(version, str):
        raise ValueError("took_effect document_type and version must be strings")
    if _VERSION_PATTERN.fullmatch(version) is None:
        raise ValueError("took_effect version must be major.minor")
    if not isinstance(requires_reconsent, bool):
        raise ValueError("took_effect requires_reconsent must be a boolean")
    return DocumentTookEffect(
        document_type=document_type, version=version, requires_reconsent=requires_reconsent
    )
