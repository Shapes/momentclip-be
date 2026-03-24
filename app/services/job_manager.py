import json
import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Optional

from app.config import settings
from app.models import JobMode, JobStatus


def _db_path() -> str:
    os.makedirs(settings.data_dir, exist_ok=True)
    return os.path.join(settings.data_dir, "jobs.db")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobManager:
    def __init__(self):
        self._executor: Optional[ThreadPoolExecutor] = None
        self._lock = threading.Lock()
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(_db_path()) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL DEFAULT 'queued',
                    mode TEXT NOT NULL,
                    language TEXT,
                    params TEXT,
                    progress TEXT,
                    error TEXT,
                    result TEXT,
                    video_path TEXT,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT
                )
            """)
            conn.commit()

    def start(self):
        self._executor = ThreadPoolExecutor(max_workers=settings.max_workers)

    def shutdown(self):
        if self._executor:
            self._executor.shutdown(wait=False)

    def create_job(
        self,
        job_id: str,
        mode: JobMode,
        video_path: str,
        language: Optional[str] = None,
        max_clips: Optional[int] = None,
        min_duration: Optional[int] = None,
        max_duration: Optional[int] = None,
    ) -> dict:
        params = {}
        if max_clips is not None:
            params["max_clips"] = max_clips
        if min_duration is not None:
            params["min_duration"] = min_duration
        if max_duration is not None:
            params["max_duration"] = max_duration

        now = _now()
        with sqlite3.connect(_db_path()) as conn:
            conn.execute(
                """INSERT INTO jobs (id, status, mode, language, params, video_path, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (job_id, JobStatus.queued.value, mode.value, language,
                 json.dumps(params) if params else None, video_path, now),
            )
            conn.commit()

        return {"job_id": job_id, "status": "queued", "created_at": now}

    def get_job(self, job_id: str) -> Optional[dict]:
        with sqlite3.connect(_db_path()) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        if d["params"]:
            d["params"] = json.loads(d["params"])
        if d["result"]:
            d["result"] = json.loads(d["result"])
        return d

    def update_status(self, job_id: str, status: JobStatus, progress: Optional[str] = None):
        fields = ["status = ?"]
        values = [status.value]
        if progress is not None:
            fields.append("progress = ?")
            values.append(progress)
        if status == JobStatus.queued:
            pass
        elif status not in (JobStatus.completed, JobStatus.failed):
            fields.append("started_at = COALESCE(started_at, ?)")
            values.append(_now())

        values.append(job_id)
        with sqlite3.connect(_db_path()) as conn:
            conn.execute(f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?", values)
            conn.commit()

    def update_progress(self, job_id: str, progress: str):
        with sqlite3.connect(_db_path()) as conn:
            conn.execute("UPDATE jobs SET progress = ? WHERE id = ?", (progress, job_id))
            conn.commit()

    def complete_job(self, job_id: str, result: dict):
        now = _now()
        with sqlite3.connect(_db_path()) as conn:
            conn.execute(
                "UPDATE jobs SET status = ?, result = ?, completed_at = ?, progress = ? WHERE id = ?",
                (JobStatus.completed.value, json.dumps(result, ensure_ascii=False), now, "Done", job_id),
            )
            conn.commit()

    def fail_job(self, job_id: str, error: str):
        now = _now()
        with sqlite3.connect(_db_path()) as conn:
            conn.execute(
                "UPDATE jobs SET status = ?, error = ?, completed_at = ? WHERE id = ?",
                (JobStatus.failed.value, error, now, job_id),
            )
            conn.commit()

    def submit(self, fn, *args, **kwargs):
        """Submit a function to the thread pool."""
        if self._executor is None:
            raise RuntimeError("JobManager not started")
        return self._executor.submit(fn, *args, **kwargs)

    def active_count(self) -> int:
        """Approximate number of active jobs."""
        with sqlite3.connect(_db_path()) as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE status NOT IN (?, ?)",
                (JobStatus.completed.value, JobStatus.failed.value),
            ).fetchone()
        return row[0] if row else 0


# Singleton
job_manager = JobManager()
