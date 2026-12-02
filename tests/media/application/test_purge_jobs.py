from app.core.dependencies import build_module_jobs


def test_the_purge_jobs_are_scheduled_as_the_contract_says() -> None:
    crons = {job.name: job.cron for job in build_module_jobs() if job.name.startswith("media.")}

    # Hourly (staggered), hourly, daily at 22:00 UTC (03:00 in Asia/Almaty); restrict_file is
    # requested by the moderation handlers and never scheduled.
    assert crons == {
        "media.purge_abandoned_uploads": "10 * * * *",
        "media.purge_orphans": "20 * * * *",
        "media.purge_removed": "0 22 * * *",
        "media.restrict_file": None,
    }
