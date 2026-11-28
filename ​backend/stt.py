import numpy as np
from faster_whisper import WhisperModel
import torch

class SpeechRecognizer:
    def __init__(self, model_size: str = "small"):
        device = "cuda" if torch.cuda.is_available() else "cpu"
        compute_type = "float16" if device == "cuda" else "int8"
        self.model = WhisperModel(model_size, device=device, compute_type=compute_type)

    def transcribe(self, pcm_bytes: bytes) -> tuple[str, str]:
        """Returns (transcribed_text, detected_lang_code)."""
        audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        segments, info = self.model.transcribe(
            audio,
            beam_size=1,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=400),
        )
        text = " ".join(seg.text.strip() for seg in segments).strip()
        return text, info.language
