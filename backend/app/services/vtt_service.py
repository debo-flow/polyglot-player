from typing import List
from app.models import TranscriptSegment


def format_vtt_timestamp(seconds: float) -> str:
    """Formats seconds into WebVTT timestamp format: HH:MM:SS.mmm."""
    total_ms = max(0, int(round(seconds * 1000)))
    hours = total_ms // 3_600_000
    rem = total_ms % 3_600_000
    minutes = rem // 60_000
    rem %= 60_000
    secs = rem // 1000
    ms = rem % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


def generate_vtt_content(segments: List[TranscriptSegment]) -> str:
    """Builds a valid WebVTT (.vtt) file string from timed transcript segments."""
    lines = ["WEBVTT", ""]
    for idx, seg in enumerate(segments, start=1):
        start_ts = format_vtt_timestamp(seg.start)
        end_ts = format_vtt_timestamp(max(seg.end, seg.start + 0.2))
        lines.append(str(idx))
        lines.append(f"{start_ts} --> {end_ts}")
        lines.append(seg.text.strip())
        lines.append("")
    return "\n".join(lines)
