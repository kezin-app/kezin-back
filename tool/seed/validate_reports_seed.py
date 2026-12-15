"""Validate the reports seed in seed/reports/: reply templates (D-E10-5) and stop words (BRQ-04 R11).

Usage (from backend/): python -m tool.seed.validate_reports_seed [seed directory]

Offline and database-free: standard library only. Exits 1 and lists every problem found,
otherwise prints the counts.
"""

import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

SEED_DIR = Path(__file__).resolve().parents[2] / "seed" / "reports"
LANGUAGES = ("ru", "kk", "en")
PURPOSE_OUTCOMES = {
    "report_reply": ("action_taken", "no_violation_found"),
    "guest_reply": ("action_taken", "no_violation_found"),
    "appeal_decision": ("upheld", "rejected"),
    "invitation_file": ("action_taken", "no_violation_found"),
}
FORBIDDEN_WORDS = ("проверено", "безопасно", "checked", "verified", "safe")
TITLE_MAX_LENGTH = 120
BODY_MAX_LENGTH = 4000
CODE_PATTERN = re.compile(r"^[a-z_]{1,40}$")
PLACEHOLDER_PATTERN = re.compile(r"\{([a-z_]+)\}")
SEVERITIES = ("clear", "ambiguous")
TERM_MAX_LENGTH = 100


def validate(templates: Any) -> list[str]:
    if not isinstance(templates, list):
        return ["reply_templates.json: must be a list"]
    problems: list[str] = []
    seen_codes: set[str] = set()
    seen_pairs: set[tuple[str, str]] = set()
    for index, template in enumerate(templates):
        label = f"reply_templates.json[{index}]"
        if not isinstance(template, dict):
            problems.append(f"{label}: must be an object")
            continue
        code = template.get("code")
        if not isinstance(code, str) or not CODE_PATTERN.match(code):
            problems.append(f"{label}: code must match {CODE_PATTERN.pattern}")
        elif code in seen_codes:
            problems.append(f"{label}: duplicate code {code}")
        else:
            seen_codes.add(code)
        purpose, outcome = template.get("purpose"), template.get("outcome")
        if purpose not in PURPOSE_OUTCOMES or outcome not in PURPOSE_OUTCOMES.get(purpose, ()):
            problems.append(f"{label}: purpose/outcome pair is not part of the contract")
        elif (purpose, outcome) in seen_pairs:
            problems.append(f"{label}: duplicate purpose/outcome pair")
        else:
            seen_pairs.add((str(purpose), str(outcome)))
        if template.get("version") != 1:
            problems.append(f"{label}: version must be 1")
        if not isinstance(template.get("position"), int):
            problems.append(f"{label}: position must be an integer")
        texts = template.get("texts")
        if not isinstance(texts, dict) or set(texts) != set(LANGUAGES):
            problems.append(f"{label}: texts must have exactly {', '.join(LANGUAGES)}")
            continue
        for language in LANGUAGES:
            problems.extend(_text_problems(f"{label}.{language}", texts[language]))
    expected = {(p, o) for p, outcomes in PURPOSE_OUTCOMES.items() for o in outcomes}
    for purpose, outcome in sorted(expected - seen_pairs):
        problems.append(f"missing template for {purpose}/{outcome}")
    return problems


def _text_problems(label: str, text: Any) -> list[str]:
    if not isinstance(text, dict) or set(text) != {"title", "body"}:
        return [f"{label}: must have title and body"]
    problems: list[str] = []
    title, body = text["title"], text["body"]
    if not isinstance(title, str) or not title.strip() or len(title) > TITLE_MAX_LENGTH:
        problems.append(f"{label}: title must be 1-{TITLE_MAX_LENGTH} characters")
    if not isinstance(body, str) or not body.strip() or len(body) > BODY_MAX_LENGTH:
        problems.append(f"{label}: body must be 1-{BODY_MAX_LENGTH} characters")
        return problems
    for word in FORBIDDEN_WORDS:
        if word in body.lower() or word in str(title).lower():
            problems.append(f"{label}: contains the forbidden word {word!r}")
    for name in PLACEHOLDER_PATTERN.findall(body):
        if name != "case_number":
            problems.append(f"{label}: unknown placeholder {{{name}}}")
    return problems


def validate_stop_words(words: Any) -> list[str]:
    """Each term is stored as written, so it must already be in its normalized form (Decision
    D-21). A term appears once across the languages, because matching ignores the language."""
    if not isinstance(words, list) or not words:
        return ["stop_words.json: must be a non-empty list"]
    problems: list[str] = []
    seen: set[str] = set()
    for index, word in enumerate(words):
        label = f"stop_words.json[{index}]"
        if not isinstance(word, dict):
            problems.append(f"{label}: must be an object")
            continue
        severity = word.get("severity")
        if severity not in SEVERITIES:
            problems.append(f"{label}: severity must be one of {', '.join(SEVERITIES)}")
        keys = {"term", "language", "severity"}
        if severity == "ambiguous":
            keys.add("reason")
            reason = word.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                problems.append(f"{label}: an ambiguous term needs a reason")
        if set(word) != keys:
            problems.append(f"{label}: keys must be exactly {', '.join(sorted(keys))}")
        if word.get("language") not in LANGUAGES:
            problems.append(f"{label}: language must be one of {', '.join(LANGUAGES)}")
        term = word.get("term")
        if not isinstance(term, str) or not any(char.isalnum() for char in term):
            problems.append(f"{label}: term must contain a letter or digit")
            continue
        if len(term) > TERM_MAX_LENGTH:
            problems.append(f"{label}: term must be at most {TERM_MAX_LENGTH} characters")
        folded = unicodedata.normalize("NFKC", term).lower().replace("ё", "е")
        if term != " ".join(folded.split()):
            problems.append(f"{label}: term {term!r} is not in its normalized form")
        if term in seen:
            problems.append(f"{label}: duplicate term {term!r}")
        seen.add(term)
    return problems


def _load(path: Path) -> Any:
    if not path.is_file():
        raise ValueError(f"{path} is missing")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path.name}: {error}") from error


def main(argv: list[str]) -> int:
    directory = Path(argv[0]) if argv else SEED_DIR
    try:
        templates = _load(directory / "reply_templates.json")
        words = _load(directory / "stop_words.json")
    except ValueError as error:
        print(f"seed-check error: {error}", file=sys.stderr)
        return 1
    problems = [*validate(templates), *validate_stop_words(words)]
    for problem in problems:
        print(f"seed-check error: {problem}", file=sys.stderr)
    if problems:
        return 1
    print(f"seed-check: report reply templates OK: {len(templates)} templates")
    print(f"seed-check: stop words OK: {len(words)} terms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
