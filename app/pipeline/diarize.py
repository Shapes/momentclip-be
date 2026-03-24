import os
import string
import tempfile
import time
import warnings
from typing import Callable, Optional

from pyannoteai.sdk import Client

from app.config import settings
from app.pipeline.transcribe import extract_audio, get_audio_duration

warnings.filterwarnings("ignore", module="pyannoteai")


def _speaker_label(speaker_id: str) -> str:
    """Convert pyannote speaker IDs (SPEAKER_00) to letters (A, B, C)."""
    try:
        idx = int(speaker_id.split("_")[-1])
        if idx < 26:
            return string.ascii_uppercase[idx]
        return f"S{idx}"
    except (ValueError, IndexError):
        return speaker_id


def diarize_audio(
    video_path: str,
    on_progress: Optional[Callable[[str], None]] = None,
) -> list[dict]:
    """Speaker diarization via pyannote.ai cloud API.
    Returns list of {"start", "end", "speaker"} segments.
    """
    log = on_progress or (lambda msg: None)
    api_key = settings.pyannote_api_key or os.environ.get("PYANNOTE_API_KEY", "")
    if not api_key:
        raise RuntimeError("PYANNOTE_API_KEY not set")

    client = Client(api_key)

    with tempfile.TemporaryDirectory(prefix="momentclip_diarize_") as tmp_dir:
        audio_path = os.path.join(tmp_dir, "audio.mp3")
        log("Extracting audio for diarization...")
        extract_audio(video_path, audio_path)

        log("Uploading to pyannote.ai...")
        media_url = client.upload(audio_path)

        log("Running diarization...")
        job_id = client.diarize(media_url, model=settings.pyannote_model)
        result = client.retrieve(job_id)
        log("Diarization complete")

    diarization = result.get("output", {}).get("diarization", [])
    raw_segments = diarization if isinstance(diarization, list) else diarization.get("segments", [])

    segments = []
    for seg in raw_segments:
        segments.append({
            "start": round(seg["start"], 2),
            "end": round(seg["end"], 2),
            "speaker": _speaker_label(seg["speaker"]),
        })
    return segments


def merge_speaker_labels(
    whisper_segments: list[dict],
    diarize_segments: list[dict],
) -> list[dict]:
    """Assign speaker labels to whisper segments by timestamp overlap."""
    result = []
    for w in whisper_segments:
        speaker_overlap: dict[str, float] = {}
        for d in diarize_segments:
            overlap_start = max(w["start"], d["start"])
            overlap_end = min(w["end"], d["end"])
            if overlap_start < overlap_end:
                overlap_duration = overlap_end - overlap_start
                speaker = d["speaker"]
                speaker_overlap[speaker] = speaker_overlap.get(speaker, 0.0) + overlap_duration

        best_speaker = max(speaker_overlap, key=speaker_overlap.get) if speaker_overlap else "?"
        result.append({
            "start": w["start"],
            "end": w["end"],
            "text": w["text"],
            "speaker": best_speaker,
        })
    return result


def get_speaker_summary(segments: list[dict]) -> dict[str, dict]:
    """Summarize each speaker's talk time and segments."""
    speakers: dict[str, dict] = {}
    for seg in segments:
        label = seg.get("speaker", "?")
        if label not in speakers:
            speakers[label] = {
                "talk_time": 0.0,
                "segment_count": 0,
                "first_text": seg["text"],
                "sample_text": seg["text"],
                "longest_duration": 0.0,
            }
        info = speakers[label]
        duration = seg["end"] - seg["start"]
        info["talk_time"] += duration
        info["segment_count"] += 1
        if duration > info["longest_duration"]:
            info["longest_duration"] = duration
            info["sample_text"] = seg["text"]
    for info in speakers.values():
        del info["longest_duration"]
    return speakers
