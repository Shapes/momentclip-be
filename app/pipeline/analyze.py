import json
import os
import subprocess
import tempfile
from typing import Callable, Optional

from anthropic import Anthropic

from app.config import settings
from app.models import JobMode
from app.pipeline.prompts.base import format_transcript, USER_PROMPT_TEMPLATE
from app.pipeline.prompts import interview_1on1, interview_multi, travel


PROMPT_REGISTRY = {
    JobMode.interview_1on1: {
        "system": interview_1on1.SYSTEM_PROMPT,
        "mode_instructions": interview_1on1.MODE_INSTRUCTIONS,
    },
    JobMode.interview_multi: {
        "system": interview_multi.SYSTEM_PROMPT,
        "mode_instructions": interview_multi.MODE_INSTRUCTIONS,
    },
    JobMode.travel: {
        "system": travel.SYSTEM_PROMPT,
        "mode_instructions": travel.MODE_INSTRUCTIONS,
    },
}


def _parse_response(text: str) -> list[dict]:
    """Parse JSON clips from Claude's response."""
    if "```json" in text:
        text = text.split("```json")[1].split("```")[0]
    elif "```" in text:
        text = text.split("```")[1].split("```")[0]
    result = json.loads(text.strip())
    return result.get("clips", [])


def _validate_clips(clips: list[dict], min_duration: int, max_duration: int, max_clips: int) -> list[dict]:
    """Validate clip durations and cap count."""
    validated = []
    for clip in clips:
        duration = clip["end_time"] - clip["start_time"]
        if duration < min_duration - 2 or duration > max_duration + 2:
            continue
        validated.append(clip)
    return validated[:max_clips]


def detect_scene_boundaries(video_path: str) -> str:
    """Analyze audio energy to detect silence gaps and scene transitions.
    Returns a human-readable summary for Claude.
    """
    with tempfile.TemporaryDirectory(prefix="momentclip_scenes_") as tmp_dir:
        # Extract per-second RMS energy using ffmpeg
        energy_path = os.path.join(tmp_dir, "energy.txt")
        cmd = [
            "ffmpeg", "-i", video_path,
            "-af", "astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level:file=" + energy_path,
            "-f", "null", "-"
        ]
        subprocess.run(cmd, capture_output=True, text=True)

        # Parse energy data
        timestamps = []
        energies = []
        try:
            with open(energy_path, "r") as f:
                current_time = None
                for line in f:
                    line = line.strip()
                    if line.startswith("frame:"):
                        # Extract pts_time
                        parts = line.split("pts_time:")
                        if len(parts) > 1:
                            current_time = float(parts[1].strip())
                    elif "lavfi.astats.Overall.RMS_level" in line:
                        val = line.split("=")[1].strip()
                        if current_time is not None and val != "-inf":
                            timestamps.append(current_time)
                            energies.append(float(val))
                        current_time = None
        except (FileNotFoundError, ValueError):
            return "Scene boundary data unavailable."

        if not timestamps:
            return "No audio energy data could be extracted."

        # Detect silence gaps (RMS below -40dB for 2+ seconds)
        silence_threshold = -40.0
        silence_gaps = []
        in_silence = False
        silence_start = 0.0

        for t, e in zip(timestamps, energies):
            if e < silence_threshold:
                if not in_silence:
                    in_silence = True
                    silence_start = t
            else:
                if in_silence:
                    duration = t - silence_start
                    if duration >= 2.0:
                        silence_gaps.append({
                            "start": round(silence_start, 1),
                            "end": round(t, 1),
                            "duration": round(duration, 1),
                        })
                    in_silence = False

        # Detect high-energy sections (top 20% of energy readings)
        if energies:
            sorted_e = sorted(energies, reverse=True)
            high_threshold = sorted_e[max(0, len(sorted_e) // 5)]

            high_energy_sections = []
            in_high = False
            high_start = 0.0
            for t, e in zip(timestamps, energies):
                if e > high_threshold:
                    if not in_high:
                        in_high = True
                        high_start = t
                else:
                    if in_high and t - high_start >= 3.0:
                        high_energy_sections.append({
                            "start": round(high_start, 1),
                            "end": round(t, 1),
                        })
                    in_high = False
        else:
            high_energy_sections = []

        # Format for Claude
        lines = []
        if silence_gaps:
            lines.append(f"SILENCE GAPS ({len(silence_gaps)} detected — likely scene transitions or b-roll):")
            for g in silence_gaps[:30]:  # cap at 30
                start_mm = f"{int(g['start'] // 60):02d}:{int(g['start'] % 60):02d}"
                end_mm = f"{int(g['end'] // 60):02d}:{int(g['end'] % 60):02d}"
                lines.append(f"  {g['start']}s - {g['end']}s ({start_mm} - {end_mm}): {g['duration']}s silence")
        else:
            lines.append("No significant silence gaps detected.")

        if high_energy_sections:
            lines.append(f"\nHIGH ENERGY SECTIONS ({len(high_energy_sections)} detected — likely activities or reactions):")
            for s in high_energy_sections[:20]:
                start_mm = f"{int(s['start'] // 60):02d}:{int(s['start'] % 60):02d}"
                end_mm = f"{int(s['end'] // 60):02d}:{int(s['end'] % 60):02d}"
                lines.append(f"  {s['start']}s - {s['end']}s ({start_mm} - {end_mm})")

        return "\n".join(lines)


def analyze_transcript(
    segments: list[dict],
    mode: JobMode,
    max_clips: int = None,
    min_duration: int = None,
    max_duration: int = None,
    model: str = None,
    video_path: str = None,
    on_progress: Optional[Callable[[str], None]] = None,
) -> list[dict]:
    """Analyze transcript with mode-specific prompts.
    Returns list of {"start_time", "end_time", "text", "reason"}.
    """
    log = on_progress or (lambda msg: None)
    max_clips = max_clips or settings.max_clips
    min_duration = min_duration or settings.min_clip_duration
    max_duration = max_duration or settings.max_clip_duration
    model = model or settings.claude_model

    client = Anthropic()
    prompt_config = PROMPT_REGISTRY[mode]

    system = prompt_config["system"].format(
        min_duration=min_duration,
        max_duration=max_duration,
    )

    formatted = format_transcript(segments)

    # For travel mode, add scene boundary data
    extra_context = ""
    mode_instructions = prompt_config["mode_instructions"]
    if mode == JobMode.travel and video_path:
        log("Detecting scene boundaries...")
        scene_data = detect_scene_boundaries(video_path)
        mode_instructions = mode_instructions.format(scene_data=scene_data)
    elif mode == JobMode.travel:
        mode_instructions = mode_instructions.format(scene_data="Scene boundary data not available.")

    user_msg = USER_PROMPT_TEMPLATE.format(
        mode_instructions=mode_instructions,
        max_clips=max_clips,
        min_duration=min_duration,
        max_duration=max_duration,
        extra_context=extra_context,
        transcript=formatted,
    )

    log(f"Analyzing with {model}...")
    max_attempts = 2
    for attempt in range(max_attempts):
        response = client.messages.create(
            model=model,
            max_tokens=4096,
            system=system,
            messages=[{"role": "user", "content": user_msg}],
        )

        raw_text = response.content[0].text
        clips = _parse_response(raw_text)
        validated = _validate_clips(clips, min_duration, max_duration, max_clips)

        if validated:
            log(f"Analysis complete: {len(validated)} clips selected")
            return validated

        if attempt < max_attempts - 1:
            log("Retrying analysis (invalid durations)...")

    return []
