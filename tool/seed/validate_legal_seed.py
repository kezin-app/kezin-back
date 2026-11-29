"""Validate the legal document seed in seed/legal_documents/.

Usage (from backend/): python -m tool.seed.validate_legal_seed [--production] [seed directory]

Offline and database-free: standard library only. Exits 1 and lists every problem found,
otherwise prints the counts. `--production` also rejects a file whose first line is the
placeholder marker (Q-E6-1).
"""

import sys
from dataclasses import dataclass
from pathlib import Path

DOCUMENT_TYPES = (
    "terms_of_service",
    "privacy_policy",
    "personal_data_consent",
    "consent_c2_location",
    "consent_c5_marketing",
    "community_rules",
    "organizer_terms",
    "moderation_policy",
)
LANGUAGES = ("kk", "ru", "en")
PLACEHOLDER_MARKER = "<!-- PLACEHOLDER -->"
TITLE_MAX_LENGTH = 200
SEED_DIR = Path(__file__).resolve().parents[2] / "seed" / "legal_documents"


@dataclass(frozen=True)
class SeedText:
    title: str
    summary: str
    body: str
    is_placeholder: bool


def parse_text(content: str) -> SeedText:
    """Raises `ValueError` with the reason when the file does not follow the format."""
    lines = content.splitlines()
    is_placeholder = bool(lines) and lines[0].strip() == PLACEHOLDER_MARKER
    if is_placeholder:
        lines = lines[1:]
    if not lines or lines[0].strip() != "---":
        raise ValueError("front matter must start with ---")
    try:
        end = next(index for index in range(1, len(lines)) if lines[index].strip() == "---")
    except StopIteration:
        raise ValueError("front matter is not closed by ---") from None
    fields: dict[str, str] = {}
    for line in lines[1:end]:
        key, separator, value = line.partition(":")
        if not separator:
            raise ValueError(f"front matter line without a key: {line!r}")
        fields[key.strip()] = value.strip()
    unknown = sorted(set(fields) - {"title", "summary"})
    if unknown:
        raise ValueError(f"unknown front matter keys: {', '.join(unknown)}")
    body = "\n".join(lines[end + 1 :]).strip()
    return SeedText(
        title=fields.get("title", ""),
        summary=fields.get("summary", ""),
        body=body,
        is_placeholder=is_placeholder,
    )


def validate(directory: Path, *, production: bool) -> tuple[list[str], int, int]:
    """Problems, the number of files and the number of placeholder files."""
    problems: list[str] = []
    files = 0
    placeholders = 0
    expected = {f"{kind}.{language}.md" for kind in DOCUMENT_TYPES for language in LANGUAGES}
    present = {path.name for path in directory.glob("*.md") if path.name != "README.md"}
    for name in sorted(expected - present):
        problems.append(f"{name}: missing")
    for name in sorted(present - expected):
        problems.append(f"{name}: not a document type and language of the contract")
    for name in sorted(expected & present):
        files += 1
        try:
            text = parse_text((directory / name).read_text(encoding="utf-8"))
        except ValueError as error:
            problems.append(f"{name}: {error}")
            continue
        for field in ("title", "summary", "body"):
            if not getattr(text, field):
                problems.append(f"{name}: empty {field}")
        if len(text.title) > TITLE_MAX_LENGTH:
            problems.append(f"{name}: title longer than {TITLE_MAX_LENGTH} characters")
        if text.is_placeholder:
            placeholders += 1
            if production:
                problems.append(f"{name}: placeholder text is not allowed in production")
    return problems, files, placeholders


def main(argv: list[str]) -> int:
    production = "--production" in argv
    paths = [argument for argument in argv if not argument.startswith("--")]
    directory = Path(paths[0]) if paths else SEED_DIR
    if not directory.is_dir():
        print(f"seed-check: {directory} is not a directory", file=sys.stderr)
        return 1
    problems, files, placeholders = validate(directory, production=production)
    for problem in problems:
        print(f"seed-check error: {problem}", file=sys.stderr)
    if problems:
        return 1
    print(f"seed-check: legal documents OK: {files} files, {placeholders} placeholders")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
