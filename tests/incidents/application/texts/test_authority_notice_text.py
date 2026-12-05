"""Wording of the authority notice (story 23-4; doc 10 §16; BRQ-13 R10)."""

from datetime import UTC, datetime

import pytest

from app.modules.incidents.application.texts.authority_notice_text import (
    AuthorityNoticeFacts,
    NoticeMeasure,
    NoticeUserNotification,
    authority_notice_texts,
)
from app.modules.incidents.domain.enums import (
    IncidentClassification,
    IncidentStepKind,
    NoticeChannel,
)

DISCOVERED = datetime(2026, 11, 25, 5, 0, tzinfo=UTC)  # 10:00 in Almaty


def _facts(**overrides: object) -> AuthorityNoticeFacts:
    values: dict[str, object] = {
        "incident_number": "INC-2026-001",
        "operator_name": "[FOUNDER FULL NAME]",
        "operator_contact": "[CONTACT EMAIL]",
        "responsible_person": "Responsible Person",
        "discovered_at": DISCOVERED,
        "title": "Leaked export",
        "description": "Export link reached by a third party",
        "systems": ("backend", "s3"),
        "data_categories": ("phone", "name"),
        "subjects_count_estimate": 12,
        "consequences": "Phone numbers exposed",
        "measures": (
            NoticeMeasure(
                kind=IncidentStepKind.CONTAIN,
                done_at=datetime(2026, 11, 25, 6, 0, tzinfo=UTC),
                note="Link revoked",
                classification=None,
            ),
            NoticeMeasure(
                kind=IncidentStepKind.ASSESS,
                done_at=datetime(2026, 11, 25, 7, 30, tzinfo=UTC),
                note=None,
                classification=IncidentClassification.PERSONAL_DATA_BREACH,
            ),
        ),
        "user_notifications": (
            NoticeUserNotification(
                sent_at=datetime(2026, 11, 25, 8, 0, tzinfo=UTC),
                channels=(NoticeChannel.IN_APP, NoticeChannel.PUSH, NoticeChannel.SMS),
                recipients_count=12,
            ),
        ),
    }
    values.update(overrides)
    return AuthorityNoticeFacts(**values)  # type: ignore[arg-type]


def test_the_russian_notice_lists_every_field_of_doc_10_in_almaty_time() -> None:
    ru = authority_notice_texts(_facts()).ru

    assert ru == "\n".join(
        [
            "Уведомление об инциденте, связанном с персональными данными",
            "Номер инцидента: INC-2026-001",
            "",
            "1. Оператор: [FOUNDER FULL NAME]; контакты: [CONTACT EMAIL].",
            "2. Ответственное лицо: Responsible Person.",
            "3. Дата и время обнаружения: 25.11.2026 10:00 (время Алматы).",
            "4. Характер инцидента: Leaked export.",
            "Export link reached by a third party",
            "Затронутые системы: backend, s3.",
            "5. Категории персональных данных: phone, name.",
            "6. Примерное количество субъектов персональных данных: 12.",
            "7. Вероятные последствия: Phone numbers exposed",
            "8. Принятые меры:",
            "- 25.11.2026 11:00: локализация инцидента; Link revoked",
            "- 25.11.2026 12:30: оценка инцидента; инцидент с персональными данными",
            "9. Уведомление пользователей:",
            "- 25.11.2026 13:00: в приложении, push-уведомление, SMS; получателей: 12.",
        ]
    )


def test_the_kazakh_notice_carries_the_same_facts() -> None:
    kk = authority_notice_texts(_facts()).kk

    assert kk.startswith("Дербес деректерге байланысты инцидент туралы хабарлама\n")
    assert "1. Оператор: [FOUNDER FULL NAME]; байланыс деректері: [CONTACT EMAIL]." in kk
    assert "3. Анықталған күні мен уақыты: 25.11.2026 10:00 (Алматы уақыты)." in kk
    assert "- 25.11.2026 11:00: инцидентті оқшаулау; Link revoked" in kk
    assert "- 25.11.2026 13:00: қосымшада, push-хабарлама, SMS; алушылар саны: 12." in kk


def test_missing_fields_say_not_yet_determined_and_nothing_done_yet() -> None:
    texts = authority_notice_texts(
        _facts(
            systems=(),
            data_categories=(),
            subjects_count_estimate=None,
            consequences=None,
            measures=(),
            user_notifications=(),
        )
    )

    assert "5. Категории персональных данных: пока не определено." in texts.ru
    assert "6. Примерное количество субъектов персональных данных: пока не определено." in (
        texts.ru
    )
    assert "7. Вероятные последствия: пока не определено." in texts.ru
    assert "8. Принятые меры:\nМеры пока не приняты." in texts.ru
    assert texts.ru.endswith("9. Уведомление пользователей:\nПользователи пока не уведомлены.")
    assert "Затронутые системы" not in texts.ru
    assert "5. Дербес деректер санаттары: әлі анықталған жоқ." in texts.kk
    assert "Шаралар әлі қабылданған жоқ." in texts.kk
    assert texts.kk.endswith("Пайдаланушылар әлі хабардар етілген жоқ.")


@pytest.mark.parametrize("word", ["проверено", "безопасно", "тексерілді", "қауіпсіз"])
def test_the_wording_has_no_assurance_words(word: str) -> None:
    texts = authority_notice_texts(_facts())

    assert word not in texts.ru.lower()
    assert word not in texts.kk.lower()
