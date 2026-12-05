from app.modules.events.application.dto import ParticipationEndedCommand
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository
from app.modules.events.domain.rules.edit_rules import counted_as_cancellation
from app.modules.events.domain.rules.owner_status import counts_leave_after_change


class CountLeaveAfterChangeUseCase:
    """The consumer of `participations.participation.ended`: a confirmed participant who left on
    their own after a material change raises `left_after_change_count` on the newest change saved
    before the leave, and `counted_as_cancellation` follows A8 (BRQ-04 A8). It runs on the
    worker's session and never commits.
    """

    def __init__(self, repository: EventLifecycleRepository) -> None:
        self._repository = repository

    async def execute(self, command: ParticipationEndedCommand) -> bool:
        """True when a change row was updated."""
        if not counts_leave_after_change(
            end_reason=command.end_reason,
            was_confirmed=command.was_confirmed,
            after_organizer_change=command.after_organizer_change,
        ):
            return False
        change = await self._repository.get_latest_change(
            command.event_id, command.ended_at, for_update=True
        )
        if change is None:
            return False
        left = change.left_after_change_count + 1
        await self._repository.write_change_leave_count(
            change.id,
            left,
            counted_as_cancellation(
                left_after_change_count=left,
                confirmed_count_at_change=change.confirmed_count_at_change,
                within_two_hours_of_start=change.within_two_hours_of_start,
            ),
        )
        return True
