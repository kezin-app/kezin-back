from fastapi import APIRouter

# The `/v1/reports` and `/v1/appeals` routes are added by stories 4, 5, 9 and 10, and the router
# is registered in `app/main.py` with the first of them. Until then the module serves no route.
router = APIRouter(tags=["reports"])
