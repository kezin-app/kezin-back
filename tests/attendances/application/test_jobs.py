"""The attendances jobs as the composition root builds them (CAP-7; attendances.md §7)."""

from app.core.dependencies import build_module_jobs


def test_the_timed_jobs_are_on_request_and_the_sweep_runs_every_five_minutes() -> None:
    jobs = {job.name: job for job in build_module_jobs() if job.name.startswith("attendances.")}

    assert {name: job.cron for name, job in jobs.items()} == {
        "attendances.create_author_record": None,
        "attendances.evaluate_recording": None,
        "attendances.sweep": "*/5 * * * *",
    }
