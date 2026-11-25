# Verification

- Run the narrowest useful checks after edits: formatter, type checker, tests, or app startup checks depending on what changed.
- After Python code changes, run the analyzer before finishing: `.venv/bin/python -m mypy`.
- After adding, moving or renaming a file under `app/` or `tests/`, run `make structure-check` and `make rules-check`.
- Before finishing a change, run `make validate`: format, lint, types, both rule checks and the unit tests.
- For rule-only edits, verify the rule files are present and readable; do not run unrelated application workflows.
