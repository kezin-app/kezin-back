from fastapi import APIRouter

# The `/admin/audits` reads (stories 9.5 and 9.6) are added here, with the prefix and the staff
# dependency of the admin kit (epic 13), and the router is registered in `app/main.py` with
# them. Until then the module serves no route.
router = APIRouter(tags=["admin-audits"])
