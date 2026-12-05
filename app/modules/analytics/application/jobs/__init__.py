"""Jobs analytics declares (analytics.md §7), one file per job. The composition root builds
them with their repositories and `app/worker.py` registers them."""

from app.modules.analytics.application.jobs.count_kz_users import (
    COUNT_KZ_USERS_CRON,
    COUNT_KZ_USERS_JOB_NAME,
    count_kz_users_job,
)

__all__ = ["COUNT_KZ_USERS_CRON", "COUNT_KZ_USERS_JOB_NAME", "count_kz_users_job"]
