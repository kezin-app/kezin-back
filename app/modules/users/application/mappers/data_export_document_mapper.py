"""The data export file (users.md §7; BRQ-02 S6.1, R8, AC10): `{"users": {...},
"<module>": {...}}` as UTF-8 JSON with sorted keys. The users section holds only the owner's
own data; no other person's id, name or phone is in it."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from app.common.contracts.identity import IdentityProvider, PhoneStatus
from app.modules.users.domain.entities import (
    Acknowledgment,
    ConsentRecord,
    DocumentVersion,
    ExportedAccount,
)
from app.modules.users.domain.rules.data_export import USERS_SECTION


def _documents(documents: Sequence[DocumentVersion]) -> list[dict[str, str]]:
    return [
        {"document_type": document.document_type, "version": document.version}
        for document in documents
    ]


def users_export_section(
    account: ExportedAccount,
    *,
    consents: Sequence[ConsentRecord],
    acknowledgments: Sequence[Acknowledgment],
    phone_status: PhoneStatus,
    sign_in_methods: Sequence[IdentityProvider],
) -> dict[str, Any]:
    """The users section: profile, settings, consent history, acknowledgments, phone status
    and sign-in methods."""
    return {
        "profile": {
            "display_name": account.display_name,
            "date_of_birth": (
                None if account.date_of_birth is None else account.date_of_birth.isoformat()
            ),
            "gender": None if account.gender is None else account.gender.value,
            "city_id": None if account.city_id is None else str(account.city_id),
            "interest_ids": [str(interest_id) for interest_id in account.interest_ids],
            "spoken_languages": [language.value for language in account.spoken_languages],
            "commercial": {
                "is_commercial": account.is_commercial,
                "set_by": (
                    None if account.commercial_set_by is None else account.commercial_set_by.value
                ),
            },
            "created_at": account.created_at.isoformat(),
        },
        "settings": {
            "interface_language": account.settings.interface_language.value,
            "effective_language": account.settings.effective_language.value,
            "feed_mode": account.settings.feed_mode.value,
        },
        "consents": [
            {
                "consent_type": record.consent_type.value,
                "granted": record.granted,
                "documents": _documents(record.documents),
                "method": record.method.value,
                "recorded_at": record.recorded_at.isoformat(),
            }
            for record in consents
        ],
        "acknowledgments": [
            {
                "type": acknowledgment.type.value,
                "documents": _documents(acknowledgment.documents),
                "accepted_at": acknowledgment.accepted_at.isoformat(),
            }
            for acknowledgment in acknowledgments
        ],
        "phone_status": {
            "phone_verified": phone_status.phone_verified,
            "phone_e164": phone_status.phone_e164,
        },
        "sign_in_methods": list(sign_in_methods),
    }


class InvalidModuleSectionError(ValueError):
    """A provider returned data that cannot be written to the export file."""


def validated_module_section(section: object) -> Mapping[str, object]:
    """The section of one providing module, if it is a mapping with string keys that
    serializes to JSON (no NaN or infinity); otherwise `InvalidModuleSectionError`. The
    content is never part of the error."""
    if not isinstance(section, Mapping):
        raise InvalidModuleSectionError(f"the section is a {type(section).__name__}, not a mapping")
    if not all(isinstance(key, str) for key in section):
        raise InvalidModuleSectionError("the section has a key that is not a string")
    try:
        json.dumps(dict(section), allow_nan=False, sort_keys=True)
    except (TypeError, ValueError) as error:
        raise InvalidModuleSectionError(
            f"the section is not JSON-serializable ({type(error).__name__})"
        ) from error
    return section


def data_export_document(
    users_section: Mapping[str, Any], module_sections: Mapping[str, Mapping[str, object]]
) -> bytes:
    """The file: the users section plus one section per providing module, as UTF-8 JSON with
    sorted keys. A module section named `users` is refused."""
    if USERS_SECTION in module_sections:
        raise ValueError(f"a provider may not write the {USERS_SECTION!r} section")
    document: dict[str, Any] = {USERS_SECTION: users_section}
    for module, section in module_sections.items():
        document[module] = dict(section)
    return json.dumps(document, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")
