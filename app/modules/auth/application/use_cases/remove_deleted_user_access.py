from app.modules.auth.application.dto import RemovedUserAccessDto, UserDeletionDto
from app.modules.auth.domain.interfaces.repositories import AuthRepository


class RemoveDeletedUserAccessUseCase:
    """Reaction to `users.user.deleted` v2 (auth.md §6.2; BRQ-02 S5.3, A9): delete every
    `auth_identities` and `auth_sessions` row of the user, so the phone and the provider
    identities can register a new account, and the user's `auth_staff_credentials` row if any
    (the e-mail then no longer belongs to anyone). Identity and session rows a held scope of
    module `auth` names are kept.

    Runs in the delivery's transaction, which the worker commits with the inbox row.
    """

    def __init__(self, auth_repository: AuthRepository) -> None:
        self._auth = auth_repository

    async def execute(self, deletion: UserDeletionDto) -> RemovedUserAccessDto:
        # Lock order of the staff ports: credentials row before the sessions.
        staff_credentials = await self._auth.delete_staff_credentials(deletion.user_id)
        identities = await self._auth.delete_account_identities(
            deletion.user_id, keep_ids=deletion.kept_object_ids
        )
        sessions = await self._auth.delete_account_sessions(
            deletion.user_id, keep_ids=deletion.kept_object_ids
        )
        return RemovedUserAccessDto(
            identities=identities, sessions=sessions, staff_credentials=staff_credentials
        )
