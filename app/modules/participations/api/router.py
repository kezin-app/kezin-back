from fastapi import APIRouter

# The `/v1/events/{event_id}/participation...` routes are added by stories 2-6. The router is
# registered once in `app/main.py` with the module scaffold.
router = APIRouter(tags=["participations"])
