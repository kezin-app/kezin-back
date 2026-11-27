from dataclasses import replace
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.automated_decisions import AutomatedDecisionReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.reliability import ReliabilityReader
from app.common.contracts.text_screening import TextScreeningService
from app.modules.users.application.dto import OwnProfileDto, ProfileSources, UpdateProfileCommand
from app.modules.users.application.mappers.profile_mapper import own_profile
from app.modules.users.application.operations.load_own_reliability_operation import (
    load_own_reliability,
)
from app.modules.users.application.operations.load_profile_facts_operation import (
    load_profile_facts,
)
from app.modules.users.application.operations.validate_profile_fields_operation import (
    validate_profile_fields,
)
from app.modules.users.domain.entities import AppProfile, ProfileChange
from app.modules.users.domain.exceptions import AppAccountMissingError
from app.modules.users.domain.interfaces.repositories import AccountRepository, UnitOfWork


class UpdateOwnProfileUseCase:
    """`users_update_own_profile` (users.yaml; BRQ-02 S4.1, R1, R11, 4.7; BRQ-01 R11, A16).

    Locks the users row and checks the sent fields as registration does (INVALID_DISPLAY_NAME,
    DISPLAY_NAME_NOT_ALLOWED, CATALOG_ITEM_INVALID) before writing anything, then writes only the
    sent fields. The own profile is composed from the changed row before the commit, so a failing
    read port (503) leaves nothing stored. `gender` may be cleared with null. Avatar and cover
    are never written here.
    """

    def __init__(
        self,
        accounts: AccountRepository,
        screening: TextScreeningService,
        catalogs: CatalogReader,
        sources: ProfileSources,
        reliabilities: ReliabilityReader,
        decisions: AutomatedDecisionReader,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._accounts = accounts
        self._screening = screening
        self._catalogs = catalogs
        self._sources = sources
        self._reliabilities = reliabilities
        self._decisions = decisions
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, command: UpdateProfileCommand) -> OwnProfileDto:
        try:
            own = await self._apply(user_id, command)
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return own

    async def _apply(self, user_id: UUID, command: UpdateProfileCommand) -> OwnProfileDto:
        profile = await self._accounts.lock_profile(user_id)
        if profile is None or profile.display_name is None:
            raise AppAccountMissingError()
        display_name = await validate_profile_fields(
            self._screening,
            self._catalogs,
            display_name=command.display_name,
            city_id=command.city_id,
            interest_ids=command.interest_ids,
            language=command.language,
        )
        change = ProfileChange(
            display_name=display_name,
            interest_ids=command.interest_ids,
            spoken_languages=command.spoken_languages,
            city_id=command.city_id,
            is_gender_set=command.is_gender_set,
            gender=command.gender,
        )
        now = self._clock()
        await self._accounts.update_profile(user_id, change, now)
        updated = _changed(profile, change)
        facts = await load_profile_facts(updated, command.language, self._sources)
        reliability = await load_own_reliability(
            user_id, command.language, self._reliabilities, self._decisions
        )
        return own_profile(updated, facts, reliability, now)


def _changed(profile: AppProfile, change: ProfileChange) -> AppProfile:
    return replace(
        profile,
        display_name=change.display_name or profile.display_name,
        interest_ids=(profile.interest_ids if change.interest_ids is None else change.interest_ids),
        spoken_languages=(
            profile.spoken_languages if change.spoken_languages is None else change.spoken_languages
        ),
        city_id=change.city_id or profile.city_id,
        gender=change.gender if change.is_gender_set else profile.gender,
    )
