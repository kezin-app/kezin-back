"""Wording of the notice to the authorized body (doc 10 §16; BRQ-13 S5 step 2, R10).

DRAFT pending Q-I-1: doc 10 §16 gives the fields, not the sentences. Every Russian and Kazakh
sentence of the notice lives in this module, so the legal review changes this file only.

The text holds only what staff entered about the incident and the operator settings; a missing
optional field prints an explicit "not yet determined" sentence. Times are shown in
Asia/Almaty. Pure: no I/O, no clock.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from zoneinfo import ZoneInfo

from app.modules.incidents.domain.enums import (
    IncidentClassification,
    IncidentStepKind,
    NoticeChannel,
)

ALMATY: Final = ZoneInfo("Asia/Almaty")
TIME_FORMAT: Final = "%d.%m.%Y %H:%M"

# Steps that are measures taken (incidents-design.md "Authority notice"), in checklist order.
MEASURE_STEP_KINDS: Final = (
    IncidentStepKind.CONTAIN,
    IncidentStepKind.ASSESS,
    IncidentStepKind.REMEDIATE,
)


@dataclass(frozen=True)
class NoticeMeasure:
    """One measure taken: a `contain`, `assess` or `remediate` step."""

    kind: IncidentStepKind
    done_at: datetime
    note: str | None
    classification: IncidentClassification | None


@dataclass(frozen=True)
class NoticeUserNotification:
    """One user notice already sent."""

    sent_at: datetime
    channels: tuple[NoticeChannel, ...]
    recipients_count: int


@dataclass(frozen=True)
class AuthorityNoticeFacts:
    """Everything the notice prints, read from the incident and the settings."""

    incident_number: str
    operator_name: str
    operator_contact: str
    responsible_person: str
    discovered_at: datetime
    title: str
    description: str
    systems: tuple[str, ...]
    data_categories: tuple[str, ...]
    subjects_count_estimate: int | None
    consequences: str | None
    measures: tuple[NoticeMeasure, ...]
    user_notifications: tuple[NoticeUserNotification, ...]


@dataclass(frozen=True)
class _Wording:
    heading: str
    incident_number: str
    operator: str
    responsible_person: str
    discovered_at: str
    nature: str
    systems: str
    data_categories: str
    subjects_count: str
    consequences: str
    measures: str
    user_notification: str
    not_determined: str
    no_measures: str
    users_not_notified: str
    users_notified: str
    step_labels: dict[IncidentStepKind, str]
    classification_labels: dict[IncidentClassification, str]
    channel_labels: dict[NoticeChannel, str]


_RU: Final = _Wording(
    heading="Уведомление об инциденте, связанном с персональными данными",
    incident_number="Номер инцидента: {value}",
    operator="1. Оператор: {name}; контакты: {contact}.",
    responsible_person="2. Ответственное лицо: {value}.",
    discovered_at="3. Дата и время обнаружения: {value} (время Алматы).",
    nature="4. Характер инцидента: {title}.\n{description}",
    systems="Затронутые системы: {value}.",
    data_categories="5. Категории персональных данных: {value}.",
    subjects_count="6. Примерное количество субъектов персональных данных: {value}.",
    consequences="7. Вероятные последствия: {value}",
    measures="8. Принятые меры:",
    user_notification="9. Уведомление пользователей:",
    not_determined="пока не определено",
    no_measures="Меры пока не приняты.",
    users_not_notified="Пользователи пока не уведомлены.",
    users_notified="{time}: {channels}; получателей: {count}.",
    step_labels={
        IncidentStepKind.CONTAIN: "локализация инцидента",
        IncidentStepKind.ASSESS: "оценка инцидента",
        IncidentStepKind.REMEDIATE: "устранение причин и последствий",
    },
    classification_labels={
        IncidentClassification.PERSONAL_DATA_BREACH: "инцидент с персональными данными",
        IncidentClassification.NOT_PERSONAL_DATA_BREACH: (
            "не является инцидентом с персональными данными"
        ),
    },
    channel_labels={
        NoticeChannel.IN_APP: "в приложении",
        NoticeChannel.PUSH: "push-уведомление",
        NoticeChannel.SMS: "SMS",
    },
)

_KK: Final = _Wording(
    heading="Дербес деректерге байланысты инцидент туралы хабарлама",
    incident_number="Инцидент нөмірі: {value}",
    operator="1. Оператор: {name}; байланыс деректері: {contact}.",
    responsible_person="2. Жауапты тұлға: {value}.",
    discovered_at="3. Анықталған күні мен уақыты: {value} (Алматы уақыты).",
    nature="4. Инциденттің сипаты: {title}.\n{description}",
    systems="Зардап шеккен жүйелер: {value}.",
    data_categories="5. Дербес деректер санаттары: {value}.",
    subjects_count="6. Дербес деректер субъектілерінің шамамен саны: {value}.",
    consequences="7. Ықтимал салдары: {value}",
    measures="8. Қабылданған шаралар:",
    user_notification="9. Пайдаланушыларды хабардар ету:",
    not_determined="әлі анықталған жоқ",
    no_measures="Шаралар әлі қабылданған жоқ.",
    users_not_notified="Пайдаланушылар әлі хабардар етілген жоқ.",
    users_notified="{time}: {channels}; алушылар саны: {count}.",
    step_labels={
        IncidentStepKind.CONTAIN: "инцидентті оқшаулау",
        IncidentStepKind.ASSESS: "инцидентті бағалау",
        IncidentStepKind.REMEDIATE: "себептері мен салдарын жою",
    },
    classification_labels={
        IncidentClassification.PERSONAL_DATA_BREACH: "дербес деректерге байланысты инцидент",
        IncidentClassification.NOT_PERSONAL_DATA_BREACH: (
            "дербес деректерге байланысты инцидент емес"
        ),
    },
    channel_labels={
        NoticeChannel.IN_APP: "қосымшада",
        NoticeChannel.PUSH: "push-хабарлама",
        NoticeChannel.SMS: "SMS",
    },
)


@dataclass(frozen=True)
class AuthorityNoticeTexts:
    ru: str
    kk: str


def authority_notice_texts(facts: AuthorityNoticeFacts) -> AuthorityNoticeTexts:
    """The notice in Russian and Kazakh."""
    return AuthorityNoticeTexts(ru=_render(facts, _RU), kk=_render(facts, _KK))


def _render(facts: AuthorityNoticeFacts, w: _Wording) -> str:
    nature = w.nature.format(title=facts.title, description=facts.description)
    if facts.systems:
        nature = f"{nature}\n{w.systems.format(value=', '.join(facts.systems))}"
    lines = [
        w.heading,
        w.incident_number.format(value=facts.incident_number),
        "",
        w.operator.format(name=facts.operator_name, contact=facts.operator_contact),
        w.responsible_person.format(value=facts.responsible_person),
        w.discovered_at.format(value=_time(facts.discovered_at)),
        nature,
        w.data_categories.format(value=_listed(facts.data_categories, w)),
        w.subjects_count.format(value=_count(facts.subjects_count_estimate, w)),
        w.consequences.format(value=_consequences(facts.consequences, w)),
        w.measures,
        *_measure_lines(facts.measures, w),
        w.user_notification,
        *_notification_lines(facts.user_notifications, w),
    ]
    return "\n".join(lines)


def _time(value: datetime) -> str:
    return value.astimezone(ALMATY).strftime(TIME_FORMAT)


def _listed(values: Sequence[str], w: _Wording) -> str:
    return ", ".join(values) if values else w.not_determined


def _count(value: int | None, w: _Wording) -> str:
    return str(value) if value is not None else w.not_determined


def _consequences(value: str | None, w: _Wording) -> str:
    if value is None or not value.strip():
        return f"{w.not_determined}."
    return value


def _measure_lines(measures: Sequence[NoticeMeasure], w: _Wording) -> list[str]:
    if not measures:
        return [w.no_measures]
    lines = []
    for measure in measures:
        parts = [w.step_labels[measure.kind]]
        label = (
            w.classification_labels.get(measure.classification)
            if measure.classification is not None
            else None
        )
        if label is not None:
            parts.append(label)
        if measure.note:
            parts.append(measure.note)
        lines.append(f"- {_time(measure.done_at)}: {'; '.join(parts)}")
    return lines


def _notification_lines(notices: Sequence[NoticeUserNotification], w: _Wording) -> list[str]:
    if not notices:
        return [w.users_not_notified]
    return [
        "- "
        + w.users_notified.format(
            time=_time(notice.sent_at),
            channels=", ".join(w.channel_labels[channel] for channel in notice.channels),
            count=notice.recipients_count,
        )
        for notice in notices
    ]
