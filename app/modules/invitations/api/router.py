from fastapi import APIRouter

# The `/v1/events/{event_id}/private-link`, `/v1/private-links` and `/v1/invitations` routes are
# added by stories 2-6. The router is registered once in `app/main.py` with the module scaffold.
router = APIRouter(tags=["invitations"])
