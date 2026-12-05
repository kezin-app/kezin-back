from enum import StrEnum


class EventType(StrEnum):
    PUBLIC = "public"
    PRIVATE = "private"


class EventState(StrEnum):
    DRAFT = "draft"
    UNDER_REVIEW = "under_review"
    PUBLISHED = "published"
    HIDDEN = "hidden"
    CANCELLED = "cancelled"
    COMPLETED = "completed"


class EventLanguage(StrEnum):
    RU = "ru"
    KK = "kk"
    EN = "en"
    OTHER = "other"


class JoinPolicy(StrEnum):
    OPEN = "open"
    APPROVAL = "approval"


class RestrictionGender(StrEnum):
    FEMALE = "female"
    MALE = "male"


class RestrictionJustification(StrEnum):
    COMFORT_AND_TRUST_IN_GROUP = "comfort_and_trust_in_group"
    AGE_APPROPRIATE_ACTIVITY = "age_appropriate_activity"
    VENUE_OR_LEGAL_REQUIREMENT = "venue_or_legal_requirement"


class SkillLevel(StrEnum):
    ANY = "any"
    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


class ReviewReason(StrEnum):
    PILOT = "pilot"
    TWO_PERSON = "two_person"
    GENDER_RESTRICTED = "gender_restricted"
    STOP_WORD_AMBIGUOUS = "stop_word_ambiguous"
    STOP_WORD_AUTO_HIDDEN = "stop_word_auto_hidden"


class CancelReasonCode(StrEnum):
    WEATHER_OR_FORCE_MAJEURE = "weather_or_force_majeure"
    NOT_ENOUGH_PARTICIPANTS = "not_enough_participants"
    ORGANIZER_CANNOT_ATTEND = "organizer_cannot_attend"
    VENUE_UNAVAILABLE = "venue_unavailable"
    OTHER = "other"
    ACCOUNT_DELETED = "account_deleted"
    MODERATOR_DECISION = "moderator_decision"


class ActorKind(StrEnum):
    ORGANIZER = "organizer"
    MODERATOR = "moderator"
    SYSTEM = "system"


class PublishVia(StrEnum):
    DIRECT = "direct"
    REVIEW_APPROVED = "review_approved"
    AUTO_APPROVED = "auto_approved"
    RESUBMITTED = "resubmitted"
    RESTORED = "restored"
    REINSTATED = "reinstated"


class EventAudience(StrEnum):
    ORGANIZER = "organizer"
    MEMBER = "member"
    PUBLIC = "public"
    GUEST = "guest"
    RESTRICTED = "restricted"


class AuthorAction(StrEnum):
    EDIT = "edit"
    DUPLICATE = "duplicate"
    INVITE_LINK = "invite_link"
    CANCEL = "cancel"


class EventWarningCode(StrEnum):
    PLACE_CLOSED_AT_EVENT_TIME = "place_closed_at_event_time"
    PLACE_CLOSED_FOR_SEASON = "place_closed_for_season"
    START_WITHIN_60_MINUTES = "start_within_60_minutes"


class TimeGroup(StrEnum):
    TODAY = "today"
    TOMORROW = "tomorrow"
    THIS_WEEKEND = "this_weekend"
    LATER = "later"


class FeedMode(StrEnum):
    PERSONALIZED = "personalized"
    NON_PERSONALIZED = "non_personalized"


class FeedSortKey(StrEnum):
    RELEVANCE = "relevance"
    START_AT = "start_at"


class SavedSortKey(StrEnum):
    START_AT = "start_at"
    CREATED_AT = "created_at"  # when the event was saved


class UpdateOutcome(StrEnum):
    SAVED = "saved"
    HIDDEN_PENDING_REVIEW = "hidden_pending_review"
