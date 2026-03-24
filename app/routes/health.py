from fastapi import APIRouter

from app.models import HealthResponse
from app.services.job_manager import job_manager

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health():
    return HealthResponse(active_jobs=job_manager.active_count())
