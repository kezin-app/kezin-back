# Verification

Checks follow the diff, not the whole project. The change set is `git diff --name-only origin/main...HEAD` plus uncommitted files. A changed module is any `<module>` with a file under `app/modules/<module>/` or `tests/<module>/` in that set.

- While working, run only the checks for the files you touched: `ruff check` / `ruff format --check` on those files, `.venv/bin/python -m mypy` (incremental, so whole-repo is cheap), and `pytest tests/<module>` for the module you are editing.
- After adding, moving or renaming a file under `app/` or `tests/`, run `make structure-check` and `make rules-check`.
- Before finishing a change (story gate), run:
  - `make format-check lint type-check structure-check rules-check`;
  - unit tests of the changed modules plus the cross-module unit tests, always: `make test-unit TESTS="tests/<module> ... tests/common tests/unit"`. `tests/common` checks the registries every module adds to (outbox subscribers and jobs, event registry, migrations, foreign keys) and `tests/unit` the code and structure policies; together about a minute. A story that registers subscribers, jobs or events also updates the expected lists in `tests/common/test_outbox.py`;
  - integration tests of the changed modules only: `make test-up` once, then `make test-integration TESTS="tests/<module> ..."`. A linked worktree runs them on the shared test stack with its own database, Redis database and bucket.
- Run the full `make validate` and `make test-all` instead when the diff touches shared ground: a migration that changes a table owned by another module (a migration that only adds or changes this module's own tables runs the module tests plus `tests/common`, which holds the migration revision and cross-module foreign-key checks), `app/core/`, `app/common/` (shared contracts, events, idempotency), outbox or job wiring, `tests/conftest.py`, `tests/factories/` or other top-level test helpers, `pyproject.toml`, `uv.lock`, `requirements.txt`, or the Makefile. State in the PR why the full suite ran.
- A consumer of a changed public port is a changed module too: when you edit `app/modules/<module>/public/`, also test the modules that import it (`grep -rl "modules.<module>.public" app tests`).
- The epic coordinator runs the full `make validate` and `make test-all` once before marking an epic done. Full integration runs (no `TESTS`) spread over four pytest-xdist workers (`TEST_WORKERS`), each with its own database, Redis database and bucket that `make test-up` creates, and take one of two machine-wide slots: at most two run at once, others wait, so never start one for a story gate that does not touch shared ground. Scoped runs (`TESTS=...`) run in one process; `PYTEST_WORKERS=4` spreads a large one.
- Never rerun a passing check on unchanged files in the same task.
- For rule-only edits, verify the rule files are present and readable; do not run unrelated application workflows.
