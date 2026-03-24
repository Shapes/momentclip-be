"""Pipeline orchestrator — runs the full video processing pipeline for a job."""

import json
import os
import traceback

from app.config import settings
from app.models import JobMode, JobStatus
from app.services.job_manager import job_manager
from app.services import storage
from app.pipeline.transcribe import transcribe_video
from app.pipeline.diarize import diarize_audio, merge_speaker_labels
from app.pipeline.analyze import analyze_transcript
from app.pipeline.clip import cut_all_clips


def run_pipeline(job_id: str):
    """Execute the full pipeline for a job. Runs in a background thread."""
    try:
        job = job_manager.get_job(job_id)
        if not job:
            return

        mode = JobMode(job["mode"])
        video_path = job["video_path"]
        language = job.get("language")
        params = job.get("params") or {}

        max_clips = params.get("max_clips", settings.max_clips)
        min_duration = params.get("min_duration", settings.min_clip_duration)
        max_duration = params.get("max_duration", settings.max_clip_duration)

        def progress(msg: str):
            job_manager.update_progress(job_id, msg)

        # Step 1: Transcribe
        job_manager.update_status(job_id, JobStatus.transcribing, "Starting transcription...")
        job_dir = storage.job_dir(job_id)
        transcript_cache = os.path.join(job_dir, "transcript.json")

        if os.path.isfile(transcript_cache):
            with open(transcript_cache, "r", encoding="utf-8") as f:
                segments = json.load(f)
            progress("Transcript loaded from cache")
        else:
            segments = transcribe_video(
                video_path,
                language=language,
                on_progress=progress,
            )
            with open(transcript_cache, "w", encoding="utf-8") as f:
                json.dump(segments, f, ensure_ascii=False, indent=2)

        if not segments:
            job_manager.fail_job(job_id, "No transcript segments produced")
            return

        video_duration = segments[-1]["end"] if segments else 0.0
        speakers_detected = 0

        # Step 2: Diarize (only for interview modes)
        if mode in (JobMode.interview_1on1, JobMode.interview_multi):
            job_manager.update_status(job_id, JobStatus.diarizing, "Starting speaker diarization...")
            diarize_cache = os.path.join(job_dir, "diarized.json")

            if os.path.isfile(diarize_cache):
                with open(diarize_cache, "r", encoding="utf-8") as f:
                    diarize_segments = json.load(f)
                progress("Diarization loaded from cache")
            else:
                diarize_segments = diarize_audio(video_path, on_progress=progress)
                with open(diarize_cache, "w", encoding="utf-8") as f:
                    json.dump(diarize_segments, f, ensure_ascii=False, indent=2)

            segments = merge_speaker_labels(segments, diarize_segments)
            speakers_detected = len(set(s.get("speaker", "?") for s in segments))
            progress(f"Diarization complete: {speakers_detected} speakers")

        # Step 3: Analyze
        job_manager.update_status(job_id, JobStatus.analyzing, "Analyzing transcript...")
        clips = analyze_transcript(
            segments,
            mode=mode,
            max_clips=max_clips,
            min_duration=min_duration,
            max_duration=max_duration,
            video_path=video_path,
            on_progress=progress,
        )

        if not clips:
            job_manager.fail_job(job_id, "No impactful segments found")
            return

        # Step 4: Cut clips
        job_manager.update_status(job_id, JobStatus.cutting, f"Cutting {len(clips)} clips...")
        output_dir = storage.clip_dir(job_id)
        results = cut_all_clips(video_path, clips, output_dir)

        # Build result
        clip_results = []
        for i, r in enumerate(results, 1):
            clip_results.append({
                "index": i,
                "start_time": r["start_time"],
                "end_time": r["end_time"],
                "duration": r["duration"],
                "text": r.get("text", ""),
                "reason": r.get("reason", ""),
                "filename": r["filename"],
                "download_url": f"/api/jobs/{job_id}/clips/{r['filename']}",
            })

        result = {
            "clips": clip_results,
            "transcript_segments": len(segments),
            "speakers_detected": speakers_detected,
            "video_duration": video_duration,
        }

        job_manager.complete_job(job_id, result)

    except Exception as e:
        tb = traceback.format_exc()
        job_manager.fail_job(job_id, f"{str(e)}\n{tb}")
