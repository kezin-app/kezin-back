# Verification

Checks follow the diff, not the whole project. The change set is `git diff --name-only origin/main...HEAD` plus uncommitted files. A changed module is any `<module>` with a file under `app/modules/<module>/` or `tests/<module>/` in that set.

- While working, run only the checks for the files you touched: `ruff check` / `ruff format --check` on those files, `.venv/bin/python -m mypy` (incremental, so whole-repo is cheap), and `pytest tests/<module>` for the module you are editing.
- After adding, moving or renaming a file under `app/` or `tests/`, run `make structure-check` and `make rules-check`.
- Before finishing a change (story gate), run:
  - `make format-check lint type-check structure-check rules-check`;
  - unit tests of the changed modules only: `ENVIRONMENT=test .venv/bin/python -m pytest -m "not integration" tests/<module> ...`;
  - integration tests of the changed modules only, on this worktree's stack: `RUN_INTEGRATION_TESTS=1 ENVIRONMENT=test .venv/bin/python -m pytest -m integration tests/<module>/integration ...` (with the stack env that `make test-integration` uses).
- Run the full `make validate` and `make test-all` instead when the diff touches shared ground: a migration that changes a table owned by another module (a migration that only adds or changes this module's own tables runs the module tests plus `tests/common`, which holds the migration revision and cross-module foreign-key checks), `app/core/`, `app/common/` (shared contracts, events, idempotency), outbox or job wiring, `tests/conftest.py`, `tests/factories/` or other top-level test helpers, `pyproject.toml`, `uv.lock`, `requirements.txt`, or the Makefile. State in the PR why the full suite ran.
- A consumer of a changed public port is a changed module too: when you edit `app/modules/<module>/public/`, also test the modules that import it (`grep -rl "modules.<module>.public" app tests`).
- The epic coordinator runs the full `make validate` and `make test-all` once before marking an epic done.
- Never rerun a passing check on unchanged files in the same task.
- For rule-only edits, verify the rule files are present and readable; do not run unrelated application workflows.
