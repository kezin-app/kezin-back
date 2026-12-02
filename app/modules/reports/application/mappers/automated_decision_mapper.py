"""Localized texts of an automated decision (reports.yaml `ReportAutomatedDecisionResponse`;
BRQ-11 S4 step 1, R7, AC8). Protected attributes are never inputs and never shown."""

from app.common.localization.service import translate
from app.modules.reports.application.dto import AutomatedDecisionMetricDto
from app.modules.reports.domain.entities import AutomatedDecisionRecord
from app.modules.reports.domain.enums import AutomatedDecisionType


def decision_title(decision_type: AutomatedDecisionType) -> str:
    return translate(f"report_automated_decision_{decision_type.value}")


def decision_explanation(decision_type: AutomatedDecisionType) -> str:
    return translate(f"report_automated_explanation_{decision_type.value}")


def decision_metric(decision: AutomatedDecisionRecord) -> AutomatedDecisionMetricDto:
    """The metric and its comparison, for example `40 % < 50 %` (AC8)."""
    label = translate(f"report_metric_{decision.metric_name}")
    comparison = translate(f"report_metric_comparison_{decision.metric_name}").format(
        value=decision.metric_value, threshold=decision.threshold
    )
    return AutomatedDecisionMetricDto(
        label=label,
        value=decision.metric_value,
        threshold=decision.threshold,
        unit=decision.unit,
        comparison_text=comparison,
    )


def decision_how_to_lift(decision: AutomatedDecisionRecord) -> str:
    """The end date of a fixed measure, or the way a metric measure is lifted."""
    if decision.ends_at is not None:
        return translate("report_automated_lift_until").format(
            date=decision.ends_at.date().isoformat()
        )
    return translate(f"report_automated_lift_{decision.decision_type.value}").format(
        threshold=decision.threshold
    )


def decision_reason_text(decision: AutomatedDecisionRecord) -> str:
    """One line for the own profile: what changed and the figures behind it."""
    return f"{decision_explanation(decision.decision_type)} {decision_metric(decision).comparison_text}"
