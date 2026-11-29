import json
from datetime import date
from pathlib import Path

CALENDAR_FILE = (
    Path(__file__).resolve().parents[3] / "seed" / "app_configs" / "working_calendar.json"
)


def test_every_seeded_day_has_a_source_a_note_and_a_unique_date_in_2026_or_2027() -> None:
    document = json.loads(CALENDAR_FILE.read_text(encoding="utf-8"))

    days = [date.fromisoformat(entry["day"]) for entry in document["days"]]

    assert len(days) == len(set(days))
    assert {day.year for day in days} == {2026, 2027}
    assert all(entry["source"] and entry["note"] for entry in document["days"])
    assert "adilet.zan.kz" in document["_comment"]
    assert all(len(entry["note"]) <= 200 for entry in document["days"])
