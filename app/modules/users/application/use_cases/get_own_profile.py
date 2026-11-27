from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.automated_decisions import AutomatedDecisionReader
from app.common.contracts.reliability import ReliabilityReader
from app.modules.users.application.dto import OwnProfileDto, ProfileSources
from app.modules.users.application.mappers.profile_mapper import own_profile
from app.modules.users.application.operations.load_own_reliability_operation import (
    load_own_reliability,
)
from app.modules.users.application.operations.load_profile_facts_operation import (
    load_profile_facts,
)
from app.modules.users.domain.exceptions import AppAccountMissingError
from app.modules.users.domain.interfaces.repositories import AccountRepository


class GetOwnProfileUseCase:
    """`users_get_own_profile` (users.yaml; BRQ-02 S1.1-S1.2, S2, S3, S7, R1, R3-R5, R15).

    The public view plus the owner-only parts: gender, who set the Commercial badge and the
    reliability card. Reads only. A failing read port answers 503 `DEPENDENCY_UNAVAILABLE`.
    """

    def __init__(
        self,
        accounts: AccountRepository,
        sources: ProfileSources,
        reliabilities: ReliabilityReader,
        decisions: AutomatedDecisionReader,
        clock: Clock = utc_now,
    ) -> None:
        self._accounts = accounts
        self._sources = sources
        self._reliabilities = reliabilities
        self._decisions = decisions
        self._clock = clock

    async def execute(self, user_id: UUID, language: str) -> OwnProfileDto:
        profile = await self._accounts.get_profile(user_id)
        if profile is None:
            raise AppAccountMissingError()
        facts = await load_profile_facts(profile, language, self._sources)
        reliability = await load_own_reliability(
            user_id, language, self._reliabilities, self._decisions
        )
        return own_profile(profile, facts, reliability, self._clock())
