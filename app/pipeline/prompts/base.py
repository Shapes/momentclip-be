"""Shared prompt utilities for all modes."""


def format_transcript(segments: list[dict]) -> str:
    """Format transcript segments for Claude analysis.
    Shows raw seconds first with MM:SS in parentheses. Includes speaker labels when available.
    """
    lines = []
    for i, seg in enumerate(segments):
        start = seg["start"]
        end = seg["end"]
        start_mmss = f"{int(start // 60):02d}:{int(start % 60):02d}"
        end_mmss = f"{int(end // 60):02d}:{int(end % 60):02d}"
        speaker = f"[{seg['speaker']}] " if "speaker" in seg else ""
        lines.append(
            f"[{i}] {start:.1f} - {end:.1f} ({start_mmss} - {end_mmss}): {speaker}\"{seg['text']}\""
        )
    return "\n".join(lines)


USER_PROMPT_TEMPLATE = """Below is a timestamped transcript. Each line shows:
[segment_number] START_SECONDS - END_SECONDS (MM:SS - MM:SS): "text"

{mode_instructions}

Identify the most impactful segments (up to {max_clips} maximum), each between {min_duration} and {max_duration} seconds long. Quality over quantity — only include genuinely compelling moments.

CRITICAL: start_time and end_time must be in SECONDS (the first number on each line), NOT in MM:SS format.

{extra_context}

TRANSCRIPT:
{transcript}

Respond with ONLY a JSON object (no markdown, no explanation outside JSON):
{{"clips": [{{"start_time": 162.0, "end_time": 188.0, "text": "original language text...", "reason": "English explanation of why this is impactful"}}]}}"""
