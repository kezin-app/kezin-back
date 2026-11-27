"""Profile DTOs from the stored profile and the facts of the read ports (users.yaml; BRQ-02
S1-S3, R1, R3)."""

from datetime import datetime
from typing import Final

from app.common.contracts.attendance_stats import ProfileAttendanceStats
from app.common.contracts.automated_decisions import AutomatedDecisionInfo
from app.common.contracts.organizer_event_stats import OrganizerEventStats
from app.common.contracts.reliability import OwnReliability
from app.common.exceptions.base import InvalidDependencyStateError
from app.modules.users.application.dto import (
    OwnProfileDto,
    ProfileFactsDto,
    ProfileStatsDto,
    PublicProfileDto,
    ReliabilityDto,
    ReliabilityRestrictionDto,
    ReputationDto,
)
from app.modules.users.domain.entities import AppProfile
from app.modules.users.domain.exceptions import AppAccountMissingError
from app.modules.users.domain.rules.profile_stats import (
    has_reputation,
    months_on_platform,
    shown_attendance_rate,
)

_APPEAL_STATUSES: Final[dict[str, str | None]] = {
    "none": None,
    "open": "under_review",
    "upheld": "upheld",
    "rejected": "rejected",
}


def profile_stats(
    organizer: OrganizerEventStats, attendance: ProfileAttendanceStats
) -> ProfileStatsDto:
    reputation = (
        ReputationDto(
            events_held=organizer.events_held,
            attendance_rate_percent=shown_attendance_rate(
                attendance.recorded_events_held, attendance.attendance_rate_percent
            ),
            cancellations_90d=organizer.cancellations_90d,
            force_majeure_cancellations_90d=organizer.force_majeure_cancellations_90d,
        )
        if has_reputation(organizer.events_held)
        else None
    )
    return ProfileStatsDto(
        events_created=organizer.events_created,
        events_attended=attendance.events_attended,
        reputation=reputation,
    )


def reliability(own: OwnReliability, decision: AutomatedDecisionInfo | None) -> ReliabilityDto:
    restriction = (
        None
        if own.restriction is None or decision is None
        else ReliabilityRestrictionDto(
            since=own.restriction.applied_at,
            reason=decision.reason_text,
            decision_id=own.restriction.decision_id,
            appeal_status=_appeal_status(decision.appeal_status),
        )
    )
    return ReliabilityDto(
        percent=own.reliability_percent,
        confirmations_counted=own.counted_confirmations,
        restriction=restriction,
    )


def _appeal_status(value: str) -> str | None:
    if value not in _APPEAL_STATUSES:
        raise InvalidDependencyStateError("reports")
    return _APPEAL_STATUSES[value]


def public_profile(profile: AppProfile, facts: ProfileFactsDto, now: datetime) -> PublicProfileDto:
    if profile.display_name is None:
        raise AppAccountMissingError()
    return PublicProfileDto(
        user_id=profile.user_id,
        display_name=profile.display_name,
        avatar=facts.avatar,
        cover=facts.cover,
        interests=facts.interests,
        spoken_languages=profile.spoken_languages,
        city=facts.city,
        months_on_platform=months_on_platform(profile.created_at, now),
        is_commercial=profile.is_commercial,
        stats=facts.stats,
    )


def own_profile(
    profile: AppProfile, facts: ProfileFactsDto, own_reliability: ReliabilityDto, now: datetime
) -> OwnProfileDto:
    return OwnProfileDto(
        public=public_profile(profile, facts, now),
        commercial_set_by=profile.commercial_set_by,
        gender=profile.gender,
        reliability=own_reliability,
    )
