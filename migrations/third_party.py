"""Schema objects that Alembic applies but that belong to a third-party package.

procrastinate ships its schema as SQL. A revision executes a copy of that SQL kept in
`migrations/sql/`, named after the pinned version, so a revision never changes when the pin
moves. An upgrade of procrastinate adds its migration SQL as a new revision and a new copy.
"""

from pathlib import Path

PROCRASTINATE_VERSION = "3.12.0"
PROCRASTINATE_SCHEMA_SQL = Path(__file__).resolve().parent / "sql" / "procrastinate_3_12_0.sql"
PROCRASTINATE_OBJECT_PREFIX = "procrastinate_"

# Tables owned by procrastinate: no model maps them, autogenerate and the table-ownership
# checks skip exactly these names.
PROCRASTINATE_TABLES: frozenset[str] = frozenset(
    {
        "procrastinate_events",
        "procrastinate_jobs",
        "procrastinate_periodic_defers",
        "procrastinate_workers",
    }
)
THIRD_PARTY_TABLES: frozenset[str] = PROCRASTINATE_TABLES


class SqlScriptError(ValueError):
    pass


def _dollar_tag(script: str, position: int) -> str | None:
    end = script.find("$", position + 1)
    if end == -1:
        return None
    tag = script[position + 1 : end]
    if tag and not (tag.replace("_", "a").isalnum() and not tag[0].isdigit()):
        return None
    return script[position : end + 1]


def _is_escape_string(script: str, quote: int) -> bool:
    """True for `E'...'`, where a backslash escapes the next character."""
    if quote == 0 or script[quote - 1] not in "eE":
        return False
    return quote == 1 or not (script[quote - 2].isalnum() or script[quote - 2] == "_")


def _after_quoted(script: str, start: int) -> int:
    """The position after the string or quoted identifier that opens at `start`."""
    quote = script[start]
    backslash_escapes = quote == "'" and _is_escape_string(script, start)
    position = start + 1
    while position < len(script):
        character = script[position]
        if backslash_escapes and character == "\\":
            position += 2
        elif character != quote:
            position += 1
        elif script.startswith(quote * 2, position):
            position += 2
        else:
            return position + 1
    raise SqlScriptError(f"unterminated {quote} quote")


def split_sql_statements(script: str) -> list[str]:
    """Split a PostgreSQL script into statements.

    The async driver prepares each statement, so a script cannot be sent as one string. A
    semicolon ends a statement unless it sits in a quoted string, a quoted identifier, a
    dollar-quoted body or a comment.
    """
    statements: list[str] = []
    start = 0
    position = 0
    length = len(script)
    while position < length:
        character = script[position]
        if character == "-" and script.startswith("--", position):
            newline = script.find("\n", position)
            position = length if newline == -1 else newline + 1
        elif character == "/" and script.startswith("/*", position):
            end = script.find("*/", position + 2)
            if end == -1:
                raise SqlScriptError("unterminated block comment")
            position = end + 2
        elif character in ("'", '"'):
            position = _after_quoted(script, position)
        elif character == "$" and (tag := _dollar_tag(script, position)) is not None:
            end = script.find(tag, position + len(tag))
            if end == -1:
                raise SqlScriptError(f"unterminated {tag} body")
            position = end + len(tag)
        elif character == ";":
            statements.append(script[start:position])
            position += 1
            start = position
        else:
            position += 1
    statements.append(script[start:])
    return [statement.strip() for statement in statements if _has_sql(statement)]


def _has_sql(statement: str) -> bool:
    return any(
        line.strip() and not line.strip().startswith("--") for line in statement.splitlines()
    )


def procrastinate_schema_statements() -> list[str]:
    return split_sql_statements(PROCRASTINATE_SCHEMA_SQL.read_text(encoding="utf-8"))
