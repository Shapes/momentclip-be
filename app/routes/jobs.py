import os
import uuid

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.models import JobCreateResponse, JobMode, JobResponse, JobResult, JobStatus
from app.services.job_manager import job_manager
from app.services import storage
from app.services.pipeline import run_pipeline

router = APIRouter()


@router.post("/jobs", response_model=JobCreateResponse)
async def create_job(
    video: UploadFile = File(...),
    mode: JobMode = Form(...),
    language: str = Form(None),
    max_clips: int = Form(None),
    min_duration: int = Form(None),
    max_duration: int = Form(None),
):
    job_id = uuid.uuid4().hex[:16]

    # Save uploaded file
    ext = os.path.splitext(video.filename or "video.mp4")[1] or ".mp4"
    video_path = await storage.save_upload_stream(job_id, f"video{ext}", video)

    # Create job record
    job_manager.create_job(
        job_id=job_id,
        mode=mode,
        video_path=video_path,
        language=language,
        max_clips=max_clips,
        min_duration=min_duration,
        max_duration=max_duration,
    )

    # Submit to background worker
    job_manager.submit(run_pipeline, job_id)

    return JobCreateResponse(job_id=job_id)


@router.get("/jobs/{job_id}", response_model=JobResponse)
async def get_job(job_id: str):
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    result = None
    if job.get("result"):
        result = JobResult(**job["result"])

    return JobResponse(
        job_id=job["id"],
        status=JobStatus(job["status"]),
        mode=JobMode(job["mode"]),
        progress=job.get("progress"),
        error=job.get("error"),
        result=result,
        created_at=job["created_at"],
        started_at=job.get("started_at"),
        completed_at=job.get("completed_at"),
    )


@router.get("/jobs/{job_id}/clips/{filename}")
async def download_clip(job_id: str, filename: str):
    # Prevent path traversal
    if "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")

    path = storage.clip_path(job_id, filename)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Clip not found")

    return FileResponse(
        path,
        media_type="video/mp4",
        filename=filename,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
