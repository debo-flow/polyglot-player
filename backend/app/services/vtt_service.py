from typing import List
from app.models import TranscriptSegment

MAX_CAPTION_LINE_CHARS = 42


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


def wrap_caption_line(text: str, max_chars: int = MAX_CAPTION_LINE_CHARS) -> str:
    """
    Splits caption text longer than `max_chars` (default 42) into two balanced lines.
    Splits strictly on whitespace boundaries so Devanagari (Hindi) and Bengali
    words and matras are never broken mid-word.
    """
    normalized = " ".join(text.strip().split())
    if len(normalized) <= max_chars:
        return normalized

    words = normalized.split(" ")
    if len(words) == 1:
        return normalized

    best_split_idx = 1
    best_score = float("inf")

    for i in range(1, len(words)):
        line1 = " ".join(words[:i])
        line2 = " ".join(words[i:])

        overflow_penalty = 0
        if len(line1) > max_chars:
            overflow_penalty += (len(line1) - max_chars) * 100
        if len(line2) > max_chars:
            overflow_penalty += (len(line2) - max_chars) * 10

        balance_diff = abs(len(line1) - len(line2))
        score = overflow_penalty + balance_diff

        if score < best_score:
            best_score = score
            best_split_idx = i

    first_line = " ".join(words[:best_split_idx])
    second_line = " ".join(words[best_split_idx:])
    return f"{first_line}\n{second_line}"


def generate_vtt_content(
    segments: List[TranscriptSegment],
    max_line_chars: int = MAX_CAPTION_LINE_CHARS,
) -> str:
    """Builds a UTF-8 WebVTT (.vtt) string from timed transcript segments."""
    lines = ["WEBVTT", ""]
    for idx, seg in enumerate(segments, start=1):
        start_ts = format_vtt_timestamp(seg.start)
        end_ts = format_vtt_timestamp(max(seg.end, seg.start + 0.2))
        wrapped_text = wrap_caption_line(seg.text, max_chars=max_line_chars)
        lines.append(str(seg.id if seg.id else idx))
        lines.append(f"{start_ts} --> {end_ts}")
        lines.append(wrapped_text)
        lines.append("")
    return "\n".join(lines)
