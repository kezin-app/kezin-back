from dataclasses import replace
from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.automated_decisions import AutomatedDecisionReader
from app.common.contracts.reliability import ReliabilityReader
from app.common.events.outbox import EventOutbox
from app.modules.users.application.dto import OwnProfileDto, ProfileSources
from app.modules.users.application.mappers.profile_mapper import own_profile
from app.modules.users.application.operations.load_own_reliability_operation import (
    load_own_reliability,
)
from app.modules.users.application.operations.load_profile_facts_operation import (
    load_profile_facts,
)
from app.modules.users.domain.entities import AppProfile, CommercialChange
from app.modules.users.domain.enums import CommercialSetBy
from app.modules.users.domain.events import user_commercial_changed_event
from app.modules.users.domain.exceptions import (
    AppAccountMissingError,
    CommercialSetByModeratorError,
)
from app.modules.users.domain.interfaces.repositories import AccountRepository, UnitOfWork
from app.modules.users.domain.rules.commercial_badge import is_user_clearing_refused


class SetCommercialStatusUseCase:
    """`users_set_commercial_status` (users.yaml; BRQ-02 S7, R9, R10, A11, AC11; Decision
    Q-USERS-3).

    Locks the users row. The current value writes nothing and emits nothing, and `set_by` stays.
    Clearing a badge a moderator set is refused (409 `COMMERCIAL_SET_BY_MODERATOR`). Otherwise
    one transaction writes the value with `set_by = user` and `set_at = now` and emits
    `users.user.commercial_changed`. The own profile is composed before the commit, so a failing
    read port (503) leaves nothing stored and no event.
    """

    def __init__(
        self,
        accounts: AccountRepository,
        sources: ProfileSources,
        reliabilities: ReliabilityReader,
        decisions: AutomatedDecisionReader,
        outbox: EventOutbox,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._accounts = accounts
        self._sources = sources
        self._reliabilities = reliabilities
        self._decisions = decisions
        self._outbox = outbox
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, is_commercial: bool, language: str) -> OwnProfileDto:
        now = self._clock()
        try:
            profile, is_changed = await self._apply(user_id, is_commercial, now)
            facts = await load_profile_facts(profile, language, self._sources)
            reliability = await load_own_reliability(
                user_id, language, self._reliabilities, self._decisions
            )
            if is_changed:
                await self._unit_of_work.commit()
            else:
                await self._unit_of_work.rollback()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return own_profile(profile, facts, reliability, now)

    async def _apply(
        self, user_id: UUID, is_commercial: bool, now: datetime
    ) -> tuple[AppProfile, bool]:
        profile = await self._accounts.lock_profile(user_id)
        if profile is None or profile.display_name is None:
            raise AppAccountMissingError()
        if profile.is_commercial is is_commercial:
            return profile, False
        if is_user_clearing_refused(
            profile.is_commercial, profile.commercial_set_by, is_commercial
        ):
            raise CommercialSetByModeratorError()
        change = CommercialChange(
            is_commercial=is_commercial, set_by=CommercialSetBy.USER, set_at=now
        )
        await self._accounts.update_commercial(user_id, change, now)
        await self._outbox.emit(user_commercial_changed_event(user_id, change))
        updated = replace(profile, is_commercial=is_commercial, commercial_set_by=change.set_by)
        return updated, True
