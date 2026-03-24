import json
import os
import subprocess
import tempfile
import time
import threading
import functools
from typing import Callable, Optional

from openai import OpenAI

from app.config import settings


def _retry(max_attempts=None, delay=None, backoff=None):
    max_attempts = max_attempts or settings.max_retries
    delay = delay or settings.retry_delay
    backoff = backoff or settings.retry_backoff

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None
            for attempt in range(max_attempts):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    last_exception = e
                    if attempt < max_attempts - 1:
                        sleep_time = delay * (backoff ** attempt)
                        time.sleep(sleep_time)
            raise last_exception
        return wrapper
    return decorator


def extract_audio(video_path: str, output_path: str) -> str:
    """Extract mono 16kHz mp3 audio from video file."""
    cmd = [
        "ffmpeg", "-y",
        "-i", video_path,
        "-vn",
        "-ac", str(settings.audio_channels),
        "-ar", str(settings.audio_sample_rate),
        "-c:a", "libmp3lame",
        "-q:a", settings.audio_quality,
        output_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg audio extraction failed:\n{result.stderr}")
    return output_path


def get_audio_duration(audio_path: str) -> float:
    """Get duration of audio file in seconds."""
    cmd = [
        "ffprobe", "-v", "quiet",
        "-show_entries", "format=duration",
        "-of", "json",
        audio_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed:\n{result.stderr}")
    data = json.loads(result.stdout)
    return float(data["format"]["duration"])


def split_audio_chunks(audio_path: str, tmp_dir: str) -> list[tuple[str, float]]:
    """Split audio into chunks under size/duration limits."""
    file_size = os.path.getsize(audio_path)
    duration = get_audio_duration(audio_path)

    if file_size <= settings.max_chunk_size_bytes and duration <= settings.max_chunk_duration:
        return [(audio_path, 0.0)]

    bytes_per_second = file_size / duration
    chunk_duration_by_size = settings.max_chunk_size_bytes / bytes_per_second
    chunk_duration = min(chunk_duration_by_size, settings.max_chunk_duration)
    chunk_duration = int(chunk_duration / 30) * 30

    chunks = []
    start = 0.0
    chunk_idx = 0
    overlap = settings.chunk_overlap_seconds
    while start < duration:
        end = min(start + chunk_duration, duration)
        if end - start <= overlap and chunks:
            break
        chunk_path = os.path.join(tmp_dir, f"chunk_{chunk_idx:03d}.mp3")
        cmd = [
            "ffmpeg", "-y",
            "-i", audio_path,
            "-ss", str(start),
            "-t", str(end - start),
            "-c", "copy",
            chunk_path,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg chunk split failed:\n{result.stderr}")
        chunks.append((chunk_path, start))
        chunk_idx += 1
        next_start = end - overlap
        if next_start <= start:
            break
        start = next_start

    return chunks


@_retry()
def _transcribe_chunk(
    client: OpenAI,
    audio_path: str,
    language: Optional[str] = None,
    prompt: Optional[str] = None,
) -> list[dict]:
    """Transcribe a single audio chunk via OpenAI Whisper API."""
    kwargs = {
        "model": settings.whisper_model,
        "response_format": "verbose_json",
        "timestamp_granularities": ["segment"],
    }
    if language:
        kwargs["language"] = language
    if prompt:
        kwargs["prompt"] = prompt

    with open(audio_path, "rb") as f:
        response = client.audio.transcriptions.create(file=f, **kwargs)

    segments = []
    for seg in response.segments:
        segments.append({
            "start": seg.start,
            "end": seg.end,
            "text": seg.text.strip(),
        })
    return segments


def _merge_segments(all_chunks_segments: list[tuple[list[dict], float]]) -> list[dict]:
    """Merge segments from multiple chunks, adjusting timestamps."""
    if len(all_chunks_segments) == 1:
        return all_chunks_segments[0][0]

    merged = []
    for segments, offset in all_chunks_segments:
        for seg in segments:
            adjusted = {
                "start": round(seg["start"] + offset, 2),
                "end": round(seg["end"] + offset, 2),
                "text": seg["text"],
            }
            if merged and adjusted["start"] < merged[-1]["end"] - 0.5:
                continue
            merged.append(adjusted)
    return merged


def transcribe_video(
    video_path: str,
    language: Optional[str] = None,
    prompt: Optional[str] = None,
    on_progress: Optional[Callable[[str], None]] = None,
) -> list[dict]:
    """Full pipeline: extract audio, chunk if needed, transcribe, merge.
    Returns list of {"start": float, "end": float, "text": str} segments.
    """
    log = on_progress or (lambda msg: None)
    client = OpenAI(timeout=1800)

    with tempfile.TemporaryDirectory(prefix="momentclip_") as tmp_dir:
        audio_path = os.path.join(tmp_dir, "audio.mp3")
        log("Extracting audio...")
        extract_audio(video_path, audio_path)
        file_size_mb = os.path.getsize(audio_path) / (1024 * 1024)
        log(f"Audio extracted ({file_size_mb:.1f}MB)")

        chunks = split_audio_chunks(audio_path, tmp_dir)
        if len(chunks) > 1:
            log(f"Audio split into {len(chunks)} chunks")

        all_segments = []
        for i, (chunk_path, offset) in enumerate(chunks):
            if len(chunks) > 1:
                log(f"Transcribing chunk {i + 1}/{len(chunks)}...")
            else:
                log("Transcribing...")

            segments = _transcribe_chunk(client, chunk_path, language=language, prompt=prompt)
            all_segments.append((segments, offset))
            log(f"Chunk {i + 1} done ({len(segments)} segments)")

        merged = _merge_segments(all_segments)
        log(f"Transcription complete: {len(merged)} segments")
        return merged
