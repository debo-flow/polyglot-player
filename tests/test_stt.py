from types import SimpleNamespace

import numpy as np
import pytest

from backend.stt import SpeechRecognizer


def test_pcm_bytes_to_float32_empty_and_odd():
    assert SpeechRecognizer.pcm_bytes_to_float32(b"").size == 0
    assert SpeechRecognizer.pcm_bytes_to_float32(b"\x01").size == 0
    arr = SpeechRecognizer.pcm_bytes_to_float32(b"\x00\x00\xff\x7f\x01")
    assert arr.dtype == np.float32
    assert arr.size == 2


def test_transcribe_empty_skips_model_load():
    recognizer = SpeechRecognizer(model_size="tiny")
    assert recognizer.transcribe(b"") == ("", "")
    assert recognizer.is_loaded is False


def test_transcribe_filters_hallucinations():
    recognizer = SpeechRecognizer(model_size="tiny")
    segs = [
        SimpleNamespace(
            text="Hello world",
            no_speech_prob=0.1,
            avg_logprob=-0.2,
            compression_ratio=1.1,
        ),
        SimpleNamespace(
            text="Thanks for watching",
            no_speech_prob=0.95,
            avg_logprob=-1.5,
            compression_ratio=1.2,
        ),
        SimpleNamespace(
            text="aaaa aaaa aaaa",
            no_speech_prob=0.1,
            avg_logprob=-0.2,
            compression_ratio=3.0,
        ),
    ]
    fake_info = SimpleNamespace(language="en")

    class FakeModel:
        def transcribe(self, audio, **kwargs):
            assert kwargs["vad_filter"] is False
            return iter(segs), fake_info

    recognizer._model = FakeModel()
    text, lang = recognizer.transcribe(b"\x00\x00" * 1600)
    assert text == "Hello world"
    assert lang == "en"


def test_load_raises_clear_error_when_model_fails(monkeypatch):
    import sys

    fake_fw = SimpleNamespace(
        WhisperModel=lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_fw)
    recognizer = SpeechRecognizer(model_size="missing", device="cpu", compute_type="int8")
    with pytest.raises(RuntimeError, match="Failed to load Whisper model"):
        recognizer.load()
    assert recognizer.load_error is not None
