"""Keeps `effective_language` in step with the account's language setting (Decision D-11;
users-design.md §Effective language; BRQ-14 S1.1–S1.3, AC1–AC3)."""

from dataclasses import replace
from datetime import datetime
from uuid import UUID

from app.modules.users.domain.entities import AccountSettings, SettingsChange
from app.modules.users.domain.interfaces.repositories import AccountRepository
from app.modules.users.domain.rules.effective_language import effective_language_for


async def sync_effective_language(
    accounts: AccountRepository,
    *,
    user_id: UUID,
    settings: AccountSettings,
    request_language: str,
    now: datetime,
) -> AccountSettings:
    """Returns the settings with the effective language the rule gives. Writes the column only
    when that language differs from `settings.effective_language`; the returned object is
    `settings` itself when nothing was written. Never commits."""
    language = effective_language_for(settings.interface_language, request_language)
    if language == settings.effective_language:
        return settings
    await accounts.update_settings(user_id, SettingsChange(effective_language=language), now)
    return replace(settings, effective_language=language)
