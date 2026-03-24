import os
import shutil

from app.config import settings


def _data_path(*parts: str) -> str:
    return os.path.join(settings.data_dir, *parts)


def ensure_dirs():
    """Create data directories on startup."""
    os.makedirs(_data_path("uploads"), exist_ok=True)
    os.makedirs(_data_path("jobs"), exist_ok=True)


def job_dir(job_id: str) -> str:
    path = _data_path("jobs", job_id)
    os.makedirs(path, exist_ok=True)
    return path


def upload_path(job_id: str, filename: str) -> str:
    d = _data_path("uploads", job_id)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, filename)


def save_upload(job_id: str, filename: str, content: bytes) -> str:
    path = upload_path(job_id, filename)
    with open(path, "wb") as f:
        f.write(content)
    return path


async def save_upload_stream(job_id: str, filename: str, file) -> str:
    """Save an UploadFile by reading in chunks."""
    path = upload_path(job_id, filename)
    with open(path, "wb") as out:
        while chunk := await file.read(8 * 1024 * 1024):  # 8MB chunks
            out.write(chunk)
    return path


def clip_dir(job_id: str) -> str:
    path = os.path.join(job_dir(job_id), "clips")
    os.makedirs(path, exist_ok=True)
    return path


def clip_path(job_id: str, filename: str) -> str:
    return os.path.join(clip_dir(job_id), filename)


def cleanup_job(job_id: str):
    """Remove all files for a job."""
    for base in ["uploads", "jobs"]:
        path = _data_path(base, job_id)
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
