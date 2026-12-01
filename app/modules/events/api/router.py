from fastapi import APIRouter

# The `/v1/events` routes are added by stories 4-11 and `/v1/admin/events` by story 16. The
# router is registered once in `app/main.py` with the module skeleton (story 2).
router = APIRouter(tags=["events"])
