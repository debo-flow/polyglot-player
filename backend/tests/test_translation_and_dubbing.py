from pathlib import Path
from typing import List
from app.models import TranscriptSegment
from app.services.ffmpeg_service import compute_clamped_atempo
from app.services.translate import translate_segments
from app.services.vtt_service import generate_vtt_content, wrap_caption_line


class DummyTranslateClient:
    def __init__(self):
        self.calls: List[dict] = []

    def translate(
        self,
        values: List[str],
        source_language: str,
        target_language: str,
        format_: str = "text",
    ) -> List[dict]:
        self.calls.append(
            {
                "count": len(values),
                "source": source_language,
                "target": target_language,
            }
        )
        return [{"translatedText": f"[{target_language}] {text}"} for text in values]


def test_wrap_caption_line_preserves_devanagari_and_bengali_words():
    hindi_text = (
        "नमस्ते दोस्तों आज हम इस वीडियो में बहुभाषी कैप्शन और अनुवाद का परीक्षण कर रहे हैं"
    )
    wrapped_hi = wrap_caption_line(hindi_text, max_chars=42)
    hi_lines = wrapped_hi.split("\n")
    assert len(hi_lines) == 2
    assert len(hi_lines[0]) <= 42
    for line in hi_lines:
        for word in line.split(" "):
            assert word in set(hindi_text.split(" "))

    bengali_text = (
        "স্বাগতম বন্ধুরা আজ আমরা এই ভিডিওতে বাংলা এবং হিন্দি সাবটাইটেল পরীক্ষা করছি"
    )
    wrapped_bn = wrap_caption_line(bengali_text, max_chars=42)
    bn_lines = wrapped_bn.split("\n")
    assert len(bn_lines) == 2
    assert len(bn_lines[0]) <= 42
    for line in bn_lines:
        for word in line.split(" "):
            assert word in set(bengali_text.split(" "))


def test_generate_vtt_content_format():
    segments = [
        TranscriptSegment(
            id=1,
            start=0.0,
            end=3.45,
            text="नमस्ते दोस्तों आज हम इस वीडियो में बहुभाषी कैप्शन और अनुवाद का परीक्षण कर रहे हैं",
        ),
        TranscriptSegment(id=2, start=3.5, end=6.2, text="Short second cue."),
    ]
    vtt = generate_vtt_content(segments, max_line_chars=42)
    assert vtt.startswith("WEBVTT\n\n")
    assert "00:00:00.000 --> 00:00:03.450" in vtt
    assert "00:00:03.500 --> 00:00:06.200" in vtt


def test_translate_segments_preserves_timestamps_and_caches(tmp_path: Path):
    source_segments = [
        TranscriptSegment(
            id=i,
            start=round(i * 1.5, 3),
            end=round(i * 1.5 + 1.2, 3),
            text=f"नमस्ते वाक्य {i}",
        )
        for i in range(1, 126)
    ]
    cache_file = tmp_path / "translations.json"
    dummy_client = DummyTranslateClient()

    result = translate_segments(
        segments=source_segments,
        source_language="hi",
        cache_path=cache_file,
        client=dummy_client,
    )

    assert set(result.keys()) == {"hi", "bn", "en"}
    assert len(dummy_client.calls) == 4  # 2 target langs * 2 batches (100 + 25)
    for lang in ("hi", "bn", "en"):
        for orig, trans in zip(source_segments, result[lang]):
            assert trans.id == orig.id
            assert trans.start == orig.start
            assert trans.end == orig.end


def test_compute_clamped_atempo_bounds():
    # Exact match -> 1.0x
    assert compute_clamped_atempo(raw_duration=2.0, target_duration=2.0) == 1.0
    # Slightly faster TTS needed (2.4s into 2.0s -> 1.2x)
    assert compute_clamped_atempo(raw_duration=2.4, target_duration=2.0) == 1.2
    # Upper clamp at 1.3x
    assert compute_clamped_atempo(raw_duration=4.0, target_duration=2.0) == 1.3
    # Lower clamp at 0.8x
    assert compute_clamped_atempo(raw_duration=1.0, target_duration=2.5) == 0.8
