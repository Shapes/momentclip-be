import json
import os
import re
import subprocess
from datetime import datetime


def cut_clip(input_video: str, start: float, end: float, output_path: str) -> None:
    """Cut a clip using ffmpeg stream copy (instant, no re-encoding)."""
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start),
        "-i", input_video,
        "-t", str(end - start),
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        output_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg clip cutting failed:\n{result.stderr}")


def slugify(text: str, max_words: int = 3) -> str:
    """Create a filename-safe slug from text."""
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", "", text)
    words = text.split()[:max_words]
    return "_".join(words) if words else "clip"


def format_timestamp(seconds: float) -> str:
    """Format seconds as MMmSSs for filenames."""
    m = int(seconds // 60)
    s = int(seconds % 60)
    return f"{m:02d}m{s:02d}s"


def cut_all_clips(
    input_video: str,
    clips: list[dict],
    output_dir: str,
) -> list[dict]:
    """Cut all selected clips and write metadata."""
    os.makedirs(output_dir, exist_ok=True)
    results = []

    for i, clip in enumerate(clips, 1):
        start = clip["start_time"]
        end = clip["end_time"]
        duration = end - start
        slug = slugify(clip.get("reason", ""))
        filename = f"clip_{i:02d}_{format_timestamp(start)}_{slug}.mp4"
        output_path = os.path.join(output_dir, filename)

        try:
            cut_clip(input_video, start, end, output_path)
            results.append({**clip, "filename": filename, "duration": round(duration, 1)})
        except RuntimeError:
            pass  # Skip failed clips

    metadata = {
        "source_video": os.path.basename(input_video),
        "processed_at": datetime.now().isoformat(),
        "clips": results,
    }
    metadata_path = os.path.join(output_dir, "clips.json")
    with open(metadata_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)

    return results
