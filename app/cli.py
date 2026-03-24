#!/usr/bin/env python3
"""MomentClip CLI — process videos from the command line."""

import argparse
import hashlib
import json
import os
import shutil
import sys
import time

from app.config import settings
from app.models import JobMode
from app.pipeline.transcribe import transcribe_video
from app.pipeline.diarize import diarize_audio, merge_speaker_labels, get_speaker_summary
from app.pipeline.analyze import analyze_transcript
from app.pipeline.clip import cut_all_clips


CACHE_DIR = ".cache"


def _fmt(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _video_duration(path: str) -> float:
    import subprocess
    cmd = ["ffprobe", "-v", "quiet", "-show_entries", "format=duration", "-of", "json", path]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return 0.0
    data = json.loads(result.stdout)
    return float(data["format"]["duration"])


def main():
    parser = argparse.ArgumentParser(
        description="MomentClip — AI-powered video clip extractor",
    )
    parser.add_argument("input", help="Path to input video file")
    parser.add_argument("--mode", type=str, default="interview_1on1",
                        choices=["interview_1on1", "interview_multi", "travel"],
                        help="Processing mode (default: interview_1on1)")
    parser.add_argument("--output-dir", default="./clips", help="Output directory (default: ./clips)")
    parser.add_argument("--language", type=str, default=None, help="Language code (e.g., en, sl, de). Auto-detect if omitted")
    parser.add_argument("--max-clips", type=int, default=settings.max_clips)
    parser.add_argument("--min-duration", type=int, default=settings.min_clip_duration)
    parser.add_argument("--max-duration", type=int, default=settings.max_clip_duration)
    parser.add_argument("--dry-run", action="store_true", help="Analyze only, don't cut clips")
    parser.add_argument("--speakers", action="store_true", help="List speakers and exit")
    parser.add_argument("--speaker", type=str, metavar="LABEL", help="Focus on a specific speaker")

    args = parser.parse_args()

    if not os.path.isfile(args.input):
        print(f"Error: file not found: {args.input}")
        sys.exit(1)

    # Load .env
    try:
        from dotenv import load_dotenv
        load_dotenv(override=True)
    except ImportError:
        pass

    # Check prerequisites
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            print(f"Error: {tool} not found")
            sys.exit(1)

    mode = JobMode(args.mode)
    t_start = time.time()
    duration = _video_duration(args.input)
    print(f"[{_fmt(0)}] Starting: {os.path.basename(args.input)} ({_fmt(duration)}) — mode: {mode.value}")

    def progress(msg):
        elapsed = time.time() - t_start
        print(f"[{_fmt(elapsed)}] {msg}")

    # Cache key
    cache_key = hashlib.md5(
        f"{os.path.basename(args.input)}:{os.path.getsize(args.input)}:{os.path.getmtime(args.input)}".encode()
    ).hexdigest()[:12]

    # Transcribe
    transcript_cache = os.path.join(CACHE_DIR, f"transcript_{cache_key}.json")
    if os.path.isfile(transcript_cache):
        progress(f"Using cached transcript ({transcript_cache})")
        with open(transcript_cache, "r", encoding="utf-8") as f:
            segments = json.load(f)
    else:
        segments = transcribe_video(args.input, language=args.language, on_progress=progress)
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(transcript_cache, "w", encoding="utf-8") as f:
            json.dump(segments, f, ensure_ascii=False, indent=2)

    progress(f"Transcription: {len(segments)} segments")

    # Diarize (interview modes)
    if mode in (JobMode.interview_1on1, JobMode.interview_multi) and (args.speakers or args.speaker or mode == JobMode.interview_multi):
        diarize_cache = os.path.join(CACHE_DIR, f"diarized_{cache_key}.json")
        if os.path.isfile(diarize_cache):
            with open(diarize_cache, "r", encoding="utf-8") as f:
                diarize_segments = json.load(f)
        else:
            diarize_segments = diarize_audio(args.input, on_progress=progress)
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(diarize_cache, "w", encoding="utf-8") as f:
                json.dump(diarize_segments, f, ensure_ascii=False, indent=2)

        segments = merge_speaker_labels(segments, diarize_segments)
        speakers_found = sorted(set(s.get("speaker", "?") for s in segments))
        progress(f"Diarization: {len(speakers_found)} speakers ({', '.join(speakers_found)})")

        if args.speakers:
            summary = get_speaker_summary(segments)
            print()
            for label in sorted(summary.keys()):
                info = summary[label]
                talk_min = int(info["talk_time"] // 60)
                talk_sec = int(info["talk_time"] % 60)
                print(f"  Speaker {label} ({talk_min}:{talk_sec:02d}, {info['segment_count']} segments):")
                print(f"    First:  \"{info['first_text'][:80]}\"")
                print(f"    Sample: \"{info['sample_text'][:80]}\"")
                print()
            sys.exit(0)

        if args.speaker:
            label = args.speaker.upper().rstrip(":")
            segments = [s for s in segments if s.get("speaker") == label]
            if not segments:
                print(f"Error: No segments for speaker '{label}'. Available: {', '.join(speakers_found)}")
                sys.exit(1)
            progress(f"Filtered to speaker {label}: {len(segments)} segments")

    # Analyze
    clips = analyze_transcript(
        segments,
        mode=mode,
        max_clips=args.max_clips,
        min_duration=args.min_duration,
        max_duration=args.max_duration,
        video_path=args.input,
        on_progress=progress,
    )
    progress(f"Analysis: {len(clips)} clips selected")

    for i, clip in enumerate(clips, 1):
        start = _fmt(clip["start_time"])
        end = _fmt(clip["end_time"])
        dur = clip["end_time"] - clip["start_time"]
        print(f"\n  Clip {i}: [{start} - {end}] ({dur:.1f}s)")
        print(f"    Text: {clip.get('text', '')[:100]}")
        print(f"    Why:  {clip['reason']}")

    if not clips:
        print("\nNo impactful segments found.")
        sys.exit(0)

    if args.dry_run:
        progress("Dry run — skipping clip cutting")
    else:
        from datetime import datetime
        video_name = os.path.splitext(os.path.basename(args.input))[0]
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_dir = os.path.join(args.output_dir, f"{video_name}_{timestamp}")
        results = cut_all_clips(args.input, clips, output_dir)
        progress(f"Done! {len(results)} clips saved to {output_dir}/")


if __name__ == "__main__":
    main()
