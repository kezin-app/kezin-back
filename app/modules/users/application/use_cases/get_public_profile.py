from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.blocks import BlockReader
from app.modules.users.application.dto import ProfileSources, PublicProfileDto
from app.modules.users.application.mappers.profile_mapper import public_profile
from app.modules.users.application.operations.load_profile_facts_operation import (
    load_profile_facts,
)
from app.modules.users.domain.exceptions import ProfileNotAvailableError, UserDeletedError
from app.modules.users.domain.interfaces.repositories import AccountRepository
from app.modules.users.domain.rules.profile_visibility import (
    ProfileVisibility,
    public_profile_visibility,
)


class GetPublicProfileUseCase:
    """`users_get_public_profile` (users.yaml; BRQ-02 S1.1-S1.3, S2.2, A1, A2, A13, R1, R3,
    R15, AC1-AC3, AC13).

    Signed-in viewers only. An unknown id is not available (404 `PROFILE_NOT_AVAILABLE`); a
    deleted or deletion-pending account is gone (410 `USER_DELETED`); a staff or banned
    account, or an owner who blocked the viewer, is not available. A suspended account is
    shown. The viewer's own id returns the public view too. The view never carries phone, date
    of birth, age, gender or reliability.
    """

    def __init__(
        self,
        accounts: AccountRepository,
        blocks: BlockReader,
        sources: ProfileSources,
        clock: Clock = utc_now,
    ) -> None:
        self._accounts = accounts
        self._blocks = blocks
        self._sources = sources
        self._clock = clock

    async def execute(self, viewer_id: UUID, user_id: UUID, language: str) -> PublicProfileDto:
        profile = await self._accounts.get_profile(user_id)
        if profile is None:
            raise ProfileNotAvailableError()
        visibility = public_profile_visibility(profile.role, profile.status)
        if visibility is ProfileVisibility.DELETED:
            raise UserDeletedError()
        if visibility is ProfileVisibility.NOT_AVAILABLE:
            raise ProfileNotAvailableError()
        if viewer_id != user_id and await self._blocks.has_blocked(user_id, viewer_id):
            raise ProfileNotAvailableError()
        facts = await load_profile_facts(profile, language, self._sources)
        return public_profile(profile, facts, self._clock())
