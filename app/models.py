from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class JobMode(str, Enum):
    interview_1on1 = "interview_1on1"
    interview_multi = "interview_multi"
    travel = "travel"


class JobStatus(str, Enum):
    queued = "queued"
    transcribing = "transcribing"
    diarizing = "diarizing"
    analyzing = "analyzing"
    cutting = "cutting"
    completed = "completed"
    failed = "failed"


class ClipResult(BaseModel):
    index: int
    start_time: float
    end_time: float
    duration: float
    text: str
    reason: str
    filename: str
    download_url: str


class JobResult(BaseModel):
    clips: list[ClipResult] = []
    transcript_segments: int = 0
    speakers_detected: int = 0
    video_duration: float = 0.0


class JobResponse(BaseModel):
    job_id: str
    status: JobStatus
    mode: JobMode
    progress: Optional[str] = None
    error: Optional[str] = None
    result: Optional[JobResult] = None
    created_at: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None


class JobCreateResponse(BaseModel):
    job_id: str
    status: JobStatus = JobStatus.queued


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str = "0.1.0"
    active_jobs: int = 0
