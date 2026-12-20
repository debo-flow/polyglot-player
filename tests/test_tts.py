import asyncio

from backend import tts


def test_resolve_voice_allowlist_and_fallback():
    assert tts.resolve_voice("bn", "bn-IN-BashkarNeural") == "bn-IN-BashkarNeural"
    assert tts.resolve_voice("bn", "invalid-voice") == "bn-IN-TanishaaNeural"
    assert tts.resolve_voice("hi", None) == "hi-IN-SwaraNeural"


def test_resolve_rate_validation():
    assert tts.resolve_rate("0%") == "+0%"
    assert tts.resolve_rate("-20%") == "-20%"
    assert tts.resolve_rate("+100%") == "+100%"
    assert tts.resolve_rate("+250%") == "+10%"
    assert tts.resolve_rate("fast") == "+10%"
    assert tts.resolve_rate(None) == "+10%"


def test_has_speakable_text_unicode():
    assert tts.has_speakable_text("...") is False
    assert tts.has_speakable_text("♪ !?") is False
    assert tts.has_speakable_text("আজকের") is True
    assert tts.has_speakable_text("आज") is True
    assert tts.has_speakable_text("Hello") is True


def test_synthesize_skips_punctuation_only():
    audio, err = asyncio.run(tts.synthesize_speech_with_status("...", "bn"))
    assert audio == b""
    assert err is None


def test_synthesize_handles_no_audio_received(monkeypatch):
    class FakeNoAudio(Exception):
        pass

    class FakeCommunicate:
        def __init__(self, text, voice, rate="+10%"):
            pass

        async def stream(self):
            raise FakeNoAudio("empty")
            yield  # pragma: no cover

    class FakeEdgeTTS:
        Communicate = FakeCommunicate

    monkeypatch.setattr(tts, "edge_tts", FakeEdgeTTS())
    monkeypatch.setattr(tts, "NoAudioReceived", FakeNoAudio)
    audio, err = asyncio.run(tts.synthesize_speech_with_status("Hello", "en"))
    assert audio == b""
    assert err is not None


def test_synthesize_timeout(monkeypatch):
    class FakeCommunicate:
        def __init__(self, text, voice, rate="+10%"):
            pass

        async def stream(self):
            await asyncio.sleep(2.0)
            yield {"type": "audio", "data": b"x"}

    class FakeEdgeTTS:
        Communicate = FakeCommunicate

    monkeypatch.setattr(tts, "edge_tts", FakeEdgeTTS())
    audio, err = asyncio.run(
        tts.synthesize_speech_with_status("Hello", "en", timeout_sec=0.05)
    )
    assert audio == b""
    assert "timed out" in (err or "").lower()
