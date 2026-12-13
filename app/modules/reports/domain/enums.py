from enum import StrEnum


class CaseKind(StrEnum):
    REPORT = "report"
    APPEAL = "appeal"
    GUEST_COMPLAINT = "guest_complaint"
    EVENT_REVIEW = "event_review"
    STAFF_REPORT = "staff_report"


class CaseSource(StrEnum):
    APP = "app"
    WEB_FORM = "web_form"
    STAFF_REGISTERED = "staff_registered"
    SYSTEM = "system"


class TargetType(StrEnum):
    EVENT = "event"
    USER = "user"
    AVATAR = "avatar"
    COVER_PHOTO = "cover_photo"
    MESSAGE = "message"
    INVITATION = "invitation"
    PLATFORM = "platform"
    PHOTO = "photo"


class Category(StrEnum):
    R1 = "r1"
    R2 = "r2"
    R3 = "r3"
    R4 = "r4"
    R5 = "r5"
    R6 = "r6"
    R7 = "r7"
    R8 = "r8"
    R9 = "r9"
    R10 = "r10"
    R11 = "r11"
    R12 = "r12"
    R13 = "r13"
    R14 = "r14"
    R15 = "r15"
    R16 = "r16"
    R17 = "r17"


class Severity(StrEnum):
    S1 = "s1"
    S2 = "s2"
    S3 = "s3"
    S4 = "s4"


class CaseStatus(StrEnum):
    RECEIVED = "received"
    TRIAGED = "triaged"
    DECIDED = "decided"
    ANSWERED = "answered"
    APPEALED = "appealed"
    CLOSED = "closed"


class CaseOutcome(StrEnum):
    ACTION_TAKEN = "action_taken"
    NO_VIOLATION_FOUND = "no_violation_found"


class AppealOutcome(StrEnum):
    UPHELD = "upheld"
    REJECTED = "rejected"
    RESOLVED = "resolved"


class CloseReason(StrEnum):
    APPEAL_WINDOW_ELAPSED = "appeal_window_elapsed"
    APPEAL_FINISHED = "appeal_finished"
    RESOLVED_AUTOMATICALLY = "resolved_automatically"
    REPLIED_FINAL = "replied_final"


class AppealSubjectType(StrEnum):
    CASE_REPLY = "case_reply"
    MODERATION_DECISION = "moderation_decision"
    AUTOMATED_DECISION = "automated_decision"


class GroupKind(StrEnum):
    TARGET = "target"
    INVITATION_SENDER = "invitation_sender"


class GroupStatus(StrEnum):
    OPEN = "open"
    DECIDED = "decided"
    REPLIED = "replied"
    CLOSED = "closed"


class GroupDecision(StrEnum):
    NO_VIOLATION = "no_violation"
    WARNING = "warning"
    INVITATION_COOLDOWN = "invitation_cooldown"
    OTHER_ACTION = "other_action"


class ActorKind(StrEnum):
    STAFF = "staff"
    SYSTEM = "system"


class ActionType(StrEnum):
    APPROVE_EVENT = "approve_event"
    DECLINE_EVENT = "decline_event"
    HIDE_CONTENT = "hide_content"
    REMOVE_CONTENT = "remove_content"
    HIDE_PROFILE_PHOTO = "hide_profile_photo"
    UNPUBLISH_EVENT = "unpublish_event"
    CANCEL_EVENT = "cancel_event"
    WARN = "warn"
    RESTRICT = "restrict"
    SUSPEND = "suspend"
    BAN = "ban"
    RESTORE = "restore"
    LIFT_AUTOMATED_DECISION = "lift_automated_decision"


class RestrictionKind(StrEnum):
    NO_PUBLIC_EVENT_CREATION = "no_public_event_creation"
    APPROVAL_ONLY_JOINING = "approval_only_joining"
    INVITATION_COOLDOWN = "invitation_cooldown"


class AgeCheckOutcome(StrEnum):
    CONFIRMED_MINOR = "confirmed_minor"
    REFUTED = "refuted"
    EXPIRED = "expired"


class RestoreReason(StrEnum):
    APPEAL_UPHELD = "appeal_upheld"
    MODERATOR_LIFTED = "moderator_lifted"


class AutomatedDecisionType(StrEnum):
    APPROVAL_ONLY_JOINING = "approval_only_joining"
    INVITATION_COOLDOWN = "invitation_cooldown"
    EVENT_AUTO_HIDE = "event_auto_hide"


class AutomatedDecisionStatus(StrEnum):
    APPLIED = "applied"
    LIFTED = "lifted"


class LiftReason(StrEnum):
    APPEAL_UPHELD = "appeal_upheld"
    MODERATOR_LIFTED = "moderator_lifted"
    METRIC_RECOVERED = "metric_recovered"
    EXPIRED = "expired"


class StopWordLanguage(StrEnum):
    RU = "ru"
    KK = "kk"
    EN = "en"


class StopWordSeverity(StrEnum):
    CLEAR = "clear"
    AMBIGUOUS = "ambiguous"


class StopWordChange(StrEnum):
    ADDED = "added"
    UPDATED = "updated"
    ARCHIVED = "archived"


class ReplyTemplatePurpose(StrEnum):
    REPORT_REPLY = "report_reply"
    APPEAL_DECISION = "appeal_decision"
    INVITATION_FILE = "invitation_file"
    GUEST_REPLY = "guest_reply"


class QueueItemKind(StrEnum):
    CASE = "case"
    CASE_GROUP = "case_group"
    INVITATION_FILE = "invitation_file"


class EventReviewReason(StrEnum):
    """Why an event round is in review, as stored in the snapshot of its case (BRQ-13 R1, R3).

    The first five come from `events.event.review_requested`; reports adds the last two for the
    post-publication check and the stop-word hide.
    """

    PILOT = "pilot"
    TWO_PERSON = "two_person"
    GENDER_RESTRICTED = "gender_restricted"
    STOP_WORD_AMBIGUOUS = "stop_word_ambiguous"
    STOP_WORD_AUTO_HIDDEN = "stop_word_auto_hidden"
    POST_REVIEW_FLAGGED = "post_review_flagged"
    STOP_WORD_MATCH = "stop_word_match"
