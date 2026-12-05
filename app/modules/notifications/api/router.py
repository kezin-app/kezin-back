from fastapi import APIRouter

# The eight app operations arrive with stories 3 and 4.
router = APIRouter(prefix="/notifications", tags=["notifications"])
