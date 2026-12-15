from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.common.pagination.schemas import SortingMethod
from app.modules.reports.domain.entities import (
    AdminActionFilter,
    AdminActionRecord,
    AdminAutomatedDecisionFilter,
    AdminAutomatedDecisionRecord,
    AdminCaseDetailRecord,
    AdminCaseFilter,
    AdminCaseListEntry,
    AdminCaseState,
    AdminPartyHistoryRecord,
    AdminPoliceReportRecord,
    AdminQueueEntry,
    AdminQueueFilter,
    AppealableAction,
    AppealableCase,
    AppealableDecision,
    AutomatedDecisionRecord,
    CaseRecord,
    CaseToClose,
    CaseViewRecord,
    DeadlineCase,
    DecisionRecord,
    FinalizationState,
    InvitationCooldownRecord,
    InvitationFileReportRecord,
    InvitationFileState,
    ModerationActionRecord,
    NewAutomatedDecision,
    NewCase,
    NewCaseSnapshot,
    NewModerationAction,
    PurgedCases,
    RejectedActionRef,
    ReplyTemplateRecord,
    ReviewCaseRef,
    StopWordFilter,
    StopWordFingerprint,
    StopWordRecord,
    StopWordTerm,
    TargetHide,
)
from app.modules.reports.domain.enums import (
    AgeCheckOutcome,
    AppealOutcome,
    CaseOutcome,
    Category,
    CloseReason,
    GroupDecision,
    LiftReason,
    ReplyTemplatePurpose,
    Severity,
    StopWordLanguage,
    StopWordSeverity,
    TargetType,
)


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class CaseNumberRepository(Protocol):
    async def allocate(self, created_at: datetime) -> str:
        """Next `KZ-<year>-<6 digits>` in the caller's transaction (one statement, row-locked)."""
        ...


class OpenCaseConflictError(Exception):
    """The insert lost the race against an open case of the same reporter and target (A3)."""


class ReportCaseRepository(Protocol):
    async def find_open_report(
        self,
        reporter_user_id: UUID,
        target_type: TargetType,
        target_id: UUID | None,
        category: Category,
    ) -> CaseRecord | None:
        """The reporter's not closed `report` case on the target (BRQ-11 A3; every category for
        a message, BRQ-09 A9)."""
        ...

    async def add_case(
        self,
        case: NewCase,
        snapshot: NewCaseSnapshot | None,
        evidence_media_ids: Sequence[UUID],
    ) -> CaseRecord:
        """Insert the snapshot, the case, its `received` history row and the evidence links in
        one savepoint. Raises `OpenCaseConflictError` when the duplicate indexes reject it; the
        savepoint is rolled back and the caller's transaction stays usable."""
        ...

    async def group_on_sender(
        self, case_id: UUID, sender_user_id: UUID | None, due_at: datetime
    ) -> None:
        """Attach a one-tap invitation report to the sender's open `invitation_sender` group,
        opening it when there is none (BRQ-13 S9); keeps `nearest_due_at` the earliest."""
        ...

    async def count_invitation_spam(self, sender_user_id: UUID, since: datetime) -> int:
        """R11 cases against the sender's invitations created since `since` (BRQ-07 R5)."""
        ...

    async def group_on_target(
        self, case_id: UUID, target_type: TargetType, target_id: UUID, owner_user_id: UUID | None
    ) -> None:
        """Group the case with the other open cases on the same target (BRQ-13 A3): join the open
        `target` group, or open one when another open case exists."""
        ...


class CaseViewRepository(Protocol):
    async def get_own_case(self, user_id: UUID, case_id: UUID) -> CaseViewRecord | None:
        """The caller's own `report` or `appeal` case; None for any other id (BRQ-11 S2)."""
        ...


class CaseClosingRepository(Protocol):
    async def list_due_to_close(self, now: datetime, limit: int) -> Sequence[UUID]:
        """Ids of `answered` cases whose appeal window ended, and of `decided` cases without a
        reply step decided at least that long ago."""
        ...

    async def lock_case(self, case_id: UUID) -> CaseToClose | None:
        """Lock the case row and read what closing needs; None when it is gone."""
        ...

    async def close(
        self,
        case_id: UUID,
        reason: CloseReason,
        retention_until: datetime,
        closed_at: datetime,
        appeal_outcome: AppealOutcome | None = None,
    ) -> None:
        """Write the closed state (and the appeal outcome, for an appeal) and the `closed`
        history row, and close the case group once every member is closed."""
        ...


class ModerationActionRepository(Protocol):
    async def case_exists(self, case_id: UUID) -> bool:
        """Lock the case row; False when it does not exist."""
        ...

    async def lock_action(self, action_id: UUID) -> ModerationActionRecord | None:
        """Lock the action row and read it with its derived `is_reverted`."""
        ...

    async def add(self, action: NewModerationAction) -> None: ...

    async def list_due_starts(self, now: datetime, limit: int) -> Sequence[UUID]:
        """Actions whose `starts_at` passed and whose `applied` was never emitted."""
        ...

    async def list_due_ends(self, now: datetime, limit: int) -> Sequence[UUID]:
        """Applied actions whose `ends_at` passed and whose `ended` was never emitted."""
        ...

    async def list_due_age_checks(self, now: datetime, limit: int) -> Sequence[UUID]:
        """Suspected-minor actions whose age check is due and undecided."""
        ...

    async def lock_image(self, target_type: TargetType, target_id: UUID) -> None:
        """Serialize the hiding and lifting of one image until the transaction ends."""
        ...

    async def list_image_hides(
        self, target_type: TargetType, target_id: UUID
    ) -> Sequence[TargetHide]:
        """Lock every hide of the image that its owner did not reject, then read each with the
        facts of its case, oldest first by `appeal_until`."""
        ...

    async def list_finalization_candidates(self, now: datetime, limit: int) -> Sequence[UUID]:
        """Image hides whose appeal window passed and whose `finalized` was never emitted."""
        ...

    async def finalization_state(self, action_id: UUID) -> FinalizationState | None:
        """Lock the action and read its finalization facts; None when it is gone."""
        ...

    async def mark_finalized_emitted(self, action_id: UUID, at: datetime) -> None: ...

    async def mark_applied_emitted(self, action_id: UUID, at: datetime) -> None: ...

    async def mark_ended_emitted(self, action_id: UUID, at: datetime) -> None: ...

    async def expire_age_check(self, action_id: UUID, at: datetime) -> None:
        """Set `age_check_outcome = expired` and `age_check_decided_at`."""
        ...


class DecisionRepository(Protocol):
    async def get_decision(self, subject_user_id: UUID, action_id: UUID) -> DecisionRecord | None:
        """The action when it is addressed to `subject_user_id`, is a decision (not approve,
        restore or lift) and was not rejected by its owner; else None."""
        ...


class AutomatedDecisionRepository(Protocol):
    async def find_applied(
        self, user_id: UUID, decision_type: str, subject_id: UUID | None
    ) -> AutomatedDecisionRecord | None:
        """The applied decision the unique indexes allow: one per user and type, one per event
        for `event_auto_hide`."""
        ...

    async def add(self, decision: NewAutomatedDecision) -> bool:
        """Insert in a savepoint. False when a unique index rejected it: the decision already
        exists and the caller reads it with `find_applied`."""
        ...

    async def lock(self, decision_id: UUID) -> AutomatedDecisionRecord | None: ...

    async def lift(self, decision_id: UUID, reason: LiftReason, at: datetime) -> None: ...

    async def list_expired(self, now: datetime, limit: int) -> Sequence[UUID]:
        """Applied decisions whose `ends_at` passed."""
        ...

    async def get_for_user(
        self, user_id: UUID, decision_id: UUID
    ) -> AutomatedDecisionRecord | None: ...

    async def get_active(
        self, user_id: UUID, decision_type: str
    ) -> AutomatedDecisionRecord | None: ...

    async def find_open_appeal(self, decision_id: UUID) -> UUID | None:
        """The appeal case of the decision that is not closed."""
        ...


class StopWordRepository(Protocol):
    async def list_active(self) -> Sequence[StopWordTerm]:
        """Terms that are not archived."""
        ...

    async def fingerprint(self) -> StopWordFingerprint:
        """Row counts and the latest change time of the list, a cheap staleness check."""
        ...

    async def list_page(
        self,
        word_filter: StopWordFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[StopWordRecord], int]:
        """One page of the admin list and the total; sort keys `term`, `added_at`, `updated_at`
        (InvalidSortKeyError otherwise)."""
        ...

    async def lock(self, stop_word_id: UUID) -> StopWordRecord | None:
        """Lock one row for an edit; None when no row has this id."""
        ...

    async def has_active_duplicate(
        self, normalized_term: str, language: StopWordLanguage, *, exclude_id: UUID | None
    ) -> bool:
        """Whether another active row has this normalized term and language."""
        ...

    async def add(
        self,
        *,
        term: str,
        normalized_term: str,
        language: StopWordLanguage,
        severity: StopWordSeverity,
        staff_id: UUID,
        now: datetime,
    ) -> StopWordRecord:
        """Insert an active term. A concurrent active twin raises
        AdminReportStopWordDuplicateError (unique index)."""
        ...

    async def update(
        self,
        stop_word_id: UUID,
        *,
        term: str,
        normalized_term: str,
        severity: StopWordSeverity,
        staff_id: UUID,
        now: datetime,
    ) -> StopWordRecord:
        """Rewrite the term and severity of a locked active row and stamp the editor. A
        concurrent active twin raises AdminReportStopWordDuplicateError (unique index)."""
        ...

    async def archive(self, stop_word_id: UUID, *, staff_id: UUID, now: datetime) -> StopWordRecord:
        """Archive a locked active row (soft removal) and stamp the editor."""
        ...


class AppealRepository(Protocol):
    async def lock_own_case(self, user_id: UUID, case_id: UUID) -> AppealableCase | None:
        """Lock the caller's own `report` or `guest_complaint` case; None for any other id."""
        ...

    async def get_own_action(self, user_id: UUID, action_id: UUID) -> AppealableAction | None:
        """A decision addressed to the caller (not an approval, restore or lift, not rejected)."""
        ...

    async def get_own_decision(self, user_id: UUID, decision_id: UUID) -> AppealableDecision | None:
        """Lock an automated decision of the caller."""
        ...

    async def mark_appealed(self, case_id: UUID, at: datetime) -> None:
        """Set the case `appealed` and write the history row."""
        ...


class MergeRepository(Protocol):
    async def reattribute(self, provisional_user_id: UUID, merged_into_user_id: UUID) -> int:
        """Move the cases and case groups of the provisional account to the account it was merged
        into (Q-AUTH-1); a case that would break a unique index of the target stays. Returns the
        number of cases moved."""
        ...


class EventReviewRepository(Protocol):
    async def find_review_case(self, event_id: UUID, review_round: int) -> ReviewCaseRef | None: ...

    async def list_open_review_cases(self, event_id: UUID) -> Sequence[UUID]:
        """Ids of the event's `event_review` cases that are not closed."""
        ...

    async def next_review_round(self, event_id: UUID) -> int:
        """The round after the highest one the event has (1 when none)."""
        ...

    async def add_snapshot(self, snapshot: NewCaseSnapshot) -> None: ...

    async def get_rejected_action(self, action_id: UUID) -> RejectedActionRef | None:
        """Lock the action an owner rejected; None when it does not exist."""
        ...

    async def mark_rejected(self, action_id: UUID, reason: str, at: datetime) -> None:
        """Set `rejected_at` and `rejection_reason`; a second call changes nothing."""
        ...

    async def reopen_case(self, case_id: UUID, at: datetime) -> bool:
        """Put a decided, answered or closed case back to `received` (adversary F8); False when
        it is already open."""
        ...


class DeadlineRepository(Protocol):
    async def list_candidates(self, limit: int) -> Sequence[UUID]:
        """Cases not answered yet that still lack the 80 % or the overdue mark."""
        ...

    async def lock_case(self, case_id: UUID) -> DeadlineCase | None: ...

    async def mark(
        self, case_id: UUID, *, alerted_at: datetime | None, overdue_at: datetime | None
    ) -> None: ...


class RetentionRepository(Protocol):
    async def list_purgeable(self, now: datetime, limit: int) -> Sequence[UUID]:
        """Closed cases whose `retention_until` passed, with no police report (D-E10-4)."""
        ...

    async def purge(self, case_ids: Sequence[UUID]) -> PurgedCases:
        """Delete the cases with their history, evidence links, snapshots and empty groups; keep
        the action log by clearing its case link. Returns what media can delete."""
        ...


class AdminQueueRepository(Protocol):
    async def list_queue(
        self,
        filters: AdminQueueFilter,
        *,
        now: datetime,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[AdminQueueEntry], int]:
        """Open cases (received, triaged, decided), one entry per case, case group or invitation
        file. Raises `InvalidSortKeyError`."""
        ...

    async def list_cases(
        self,
        filters: AdminCaseFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[AdminCaseListEntry], int]:
        """Raises `InvalidSortKeyError`."""
        ...


class ReplyTemplateRepository(Protocol):
    async def list_active(
        self,
        purposes: Sequence[ReplyTemplatePurpose],
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[ReplyTemplateRecord], int]:
        """The latest active version of each template. Raises `InvalidSortKeyError`."""
        ...

    async def get_active(self, template_id: UUID) -> ReplyTemplateRecord | None:
        """The template version with this id when it is active."""
        ...


class AdminCaseRepository(Protocol):
    async def get_detail(self, case_id: UUID) -> AdminCaseDetailRecord | None: ...

    async def party_history(
        self, user_id: UUID, *, since: datetime, exclude_actions_of: Sequence[str]
    ) -> AdminPartyHistoryRecord: ...

    async def count_same_level_actions(
        self, subject_user_id: UUID, severity: Severity, since: datetime
    ) -> int:
        """Staff sanctions against the user at `severity` since `since`, reverted ones
        excluded."""
        ...

    async def lock_case(self, case_id: UUID) -> AdminCaseState | None: ...

    async def mark_decided(self, case_id: UUID, staff_id: UUID, now: datetime) -> None:
        """Set `decided` and `decided_at` and write the history row."""
        ...

    async def get_group_id(self, case_id: UUID) -> UUID | None:
        """The group id of the case without locking it; `None` for no group or no such case."""
        ...

    async def apply_triage(
        self,
        case_id: UUID,
        *,
        severity: Severity,
        target_due_at: datetime | None,
        moves_to_triaged: bool,
        staff_id: UUID,
        now: datetime,
    ) -> None:
        """Set the severity, the target deadline when given, and move `received` to `triaged`
        with a history row."""
        ...

    async def open_member_case_ids(self, group_id: UUID) -> Sequence[UUID]:
        """Not closed cases of the group, locked in id order."""
        ...

    async def has_decision_action(self, case_id: UUID, group_id: UUID | None) -> bool:
        """An action other than `restore` on the case or its group (BRQ-11 A8)."""
        ...

    async def apply_reply(
        self,
        case_id: UUID,
        *,
        outcome: CaseOutcome,
        reply_text: str,
        template_id: UUID,
        is_bad_faith: bool,
        appeal_until: datetime,
        moves_to_decided: bool,
        staff_id: UUID,
        now: datetime,
    ) -> None:
        """Store the reply and move the case to `answered`, through `decided` when it was not
        decided yet, with a history row for each status."""
        ...

    async def apply_appeal_decision(
        self,
        case_id: UUID,
        *,
        appeal_outcome: AppealOutcome,
        reply_text: str,
        template_id: UUID,
        moves_to_decided: bool,
        staff_id: UUID,
        now: datetime,
    ) -> None:
        """Store the appeal outcome and reply; `decided` with a history row when it was not.
        The caller closes the appeal (`replied_final`)."""
        ...

    async def refresh_group_due(self, group_id: UUID) -> None:
        """`nearest_due_at` = the earliest `due_at` of the member cases still awaiting a reply;
        unchanged when none is left."""
        ...

    async def set_assignee(
        self, case_ids: Sequence[UUID], assignee_staff_id: UUID | None
    ) -> None: ...

    async def add_police_report(
        self,
        case_id: UUID,
        *,
        police_report_ref: str,
        reported_at: datetime,
        note: str | None,
        staff_id: UUID,
        now: datetime,
    ) -> AdminPoliceReportRecord: ...


class AdminActionRepository(Protocol):
    async def list_for_case(self, case_id: UUID) -> Sequence[AdminActionRecord]: ...

    async def get(self, action_id: UUID) -> AdminActionRecord | None: ...

    async def list_actions(
        self,
        filters: AdminActionFilter,
        *,
        now: datetime,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[AdminActionRecord], int]:
        """A page of actions and the total; the status filter is derived at `now`."""
        ...


class AgeCheckRepository(Protocol):
    async def decide_age_check(
        self, action_id: UUID, outcome: AgeCheckOutcome, staff_id: UUID, at: datetime
    ) -> None:
        """Set the staff outcome of the age check (`age_check_outcome`, `_decided_at`,
        `_decided_by`) of a locked action."""
        ...


class AdminAutomatedDecisionRepository(Protocol):
    async def list_decisions(
        self,
        filters: AdminAutomatedDecisionFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[AdminAutomatedDecisionRecord], int]:
        """A page of automated decisions and the total. Raises `InvalidSortKeyError`."""
        ...


class InvitationFileRepository(Protocol):
    async def get_file(self, group_id: UUID) -> InvitationFileState | None:
        """The `invitation_sender` group; None for an unknown id or a group of another kind."""
        ...

    async def lock_file(self, group_id: UUID) -> InvitationFileState | None:
        """`get_file` under a row lock."""
        ...

    async def list_reports(self, group_id: UUID) -> Sequence[InvitationFileReportRecord]:
        """Every member case, oldest first."""
        ...

    async def list_cooldowns(self, sender_user_id: UUID) -> Sequence[InvitationCooldownRecord]:
        """The sender's invitation cooldowns, automated and moderator, newest first."""
        ...

    async def list_restrictions(
        self, sender_user_id: UUID, limit: int
    ) -> Sequence[AdminActionRecord]:
        """Measures against the sender from the action log, newest first; reversals, lifts and
        event approvals left out."""
        ...

    async def mark_replied(self, group_id: UUID, decision: GroupDecision, at: datetime) -> None:
        """Store the decision and move the file to `replied`: every reporter was answered."""
        ...
