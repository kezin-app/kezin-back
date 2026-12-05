from fastapi import APIRouter

# The two plans operations (`plans_list_my_events`, `plans_get_badge`) are added here by stories
# 18-4 and 18-7; the router is mounted in `app/main.py` from story 18-1.
router = APIRouter(tags=["plans"])
