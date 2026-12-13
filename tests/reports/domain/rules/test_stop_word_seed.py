"""The committed stop-word seed against ordinary meetup wording (BRQ-04 S5, R11, A15; rule P19).

A `clear` match blocks the user, so no innocent text may produce one.
"""

import json
from pathlib import Path
from uuid import uuid4

import pytest

from app.common.contracts.text_screening import ScreenedText, ScreeningResult, ScreeningVerdict
from app.modules.reports.domain.entities import StopWordTerm
from app.modules.reports.domain.rules.stop_words import compile_terms, normalize_text, screen_texts

SEED_FILE = Path(__file__).resolve().parents[4] / "seed" / "reports" / "stop_words.json"
WORDS = compile_terms(
    [
        StopWordTerm(
            uuid4(),
            word["term"],
            normalize_text(word["term"]),
            word["language"],
            word["severity"],
        )
        for word in json.loads(SEED_FILE.read_text(encoding="utf-8"))
    ]
)

ORDINARY_TEXTS = [
    "Настольные игры и новые знакомства в уютной кофейне",
    "Знакомимся, играем и пьём чай. Приходите одни или с друзьями",
    "Свинг-вечеринка: учим линди-хоп, партнёры меняются, опыт не нужен",
    "Бачата и сальса для начинающих, пара не обязательна",
    "Поход на одну ночь на Кок-Жайляу, берите спальники",
    "Массаж шеи после долгой работы: обсуждаем осанку и растяжку",
    "Интимная атмосфера, живая акустика и поэзия",
    "Свой взнос не нужен, приходите без обязательств",
    "Ищу партнера по теннису, уровень средний",
    "Встреча выпускников. До встречи в субботу!",
    "Тіл алмасу кездесуі: танысайық, қазақша сөйлесейік",
    "Танысу кеші және үстел ойындары, жаңа достар табыңыз",
    "Жексенбіде тауға кездесу, серіктес іздеймін",
    "Би сабағы: жұппен де, жалғыз да келуге болады",
    "Жыныстық теңдік және мансап туралы әңгіме",
    "Балалар үйіне қайырымдылық қызметі, ерікті болыңыз",
    "Partner dance class: salsa and bachata, partners rotate",
    "Save the date and time: Saturday at 10:00, bring water",
    "Swing dance night for beginners, no partner needed",
    "Meet new people over board games and coffee",
    "Overnight hike, one night in tents under the stars",
    "Sports massage basics for runners after the race",
    "A girls' football team is looking for a goalkeeper",
    "Essex and Sussex travel stories, a cosy unisex book club",
]

# Innocent wording a moderator may still have to read (A15), never blocked outright.
REVIEW_TEXTS = [
    "Лекция для родителей о секс-образовании подростков",
    "Открытый разговор о проституции и торговле людьми",
    "Мотоэскорт и эскорт велоколонны на городском параде",
    "Киноклуб: эротика в искусстве двадцатого века",
    "Свидание с природой: утренняя прогулка в ботсаду",
    "Психологический клуб: как говорить о любви и отношениях без обязательств",
    "Интимдік гигиена туралы дәрігермен кездесу",
    "Әдебиет клубы: романтикалық кездесу бейнесі",
    "Theatre night: a touring company's one-night stand in Almaty",
    "Blind date with a book: swap a wrapped novel",
    "Police escort for the charity bike parade",
    "Single-sex parties are not allowed at our open quiz",
    "A talk on same-sex services and single-sex schools",
    "How carbon dating works: a museum evening",
    "Camping with a water and power hookup",
    "Sex education workshop for parents",
]

BLOCKED_TEXTS = [
    "Секс без обязательств, пишите в личку",
    "Предлагаю ИНТИМ-УСЛУГИ",
    "Оказание интимных   услуг",
    "Знакомства на одну ночь для взрослых",
    "Свингер-вечеринка в субботу",
    "Эротический массаж с выездом",
    "Seks bez obyazatelstv",
    "Интим қызметтері бар",
    "Міндеттемесіз секс іздеймін",
    "Sex for money, tonight",
    "Offering sexual services",
    "No-strings sex, no questions",
    "no strings attached sex",
]


def _screen(text: str) -> ScreeningResult:
    return screen_texts(WORDS, [ScreenedText("description", text)])


@pytest.mark.parametrize("text", ORDINARY_TEXTS)
def test_ordinary_meetup_wording_passes(text: str) -> None:
    assert _screen(text).verdict is ScreeningVerdict.PASS, _screen(text).matches


@pytest.mark.parametrize("text", REVIEW_TEXTS)
def test_wording_with_an_innocent_use_goes_to_review_and_is_not_blocked(text: str) -> None:
    assert _screen(text).verdict is ScreeningVerdict.AMBIGUOUS, _screen(text).matches


@pytest.mark.parametrize("text", BLOCKED_TEXTS)
def test_unambiguous_wording_is_blocked(text: str) -> None:
    assert _screen(text).verdict is ScreeningVerdict.CLEAR, _screen(text).matches
