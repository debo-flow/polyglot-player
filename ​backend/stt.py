import logging
import os
import threading

import numpy as np

logger = logging.getLogger("polyglot.stt")

NO_SPEECH_PROB_THRESHOLD = 0.85
AVG_LOGPROB_THRESHOLD = -1.0
COMPRESSION_RATIO_THRESHOLD = 2.4


class SpeechRecognizer:
    """Thread-safe, lazily initialized Faster-Whisper speech recognizer."""

    def __init__(
        self,
        model_size: str | None = None,
        device: str | None = None,
        compute_type: str | None = None,
    ):
        self.model_size = (model_size or os.getenv("WHISPER_MODEL", "small")).strip()
        self.requested_device = (device or os.getenv("WHISPER_DEVICE", "auto")).strip()
        self.requested_compute_type = (
            compute_type or os.getenv("WHISPER_COMPUTE_TYPE", "auto")
        ).strip()
        self.device: str | None = None
        self.compute_type: str | None = None
        self._model = None
        self._lock = threading.Lock()
        self.load_error: str | None = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def _resolve_runtime(self) -> tuple[str, str]:
        device = self.requested_device.lower()
        if device == "auto":
            try:
                import torch

                device = "cuda" if torch.cuda.is_available() else "cpu"
            except ImportError:
                logger.warning("PyTorch not installed; defaulting STT device to cpu.")
                device = "cpu"

        compute_type = self.requested_compute_type.lower()
        if compute_type == "auto":
            compute_type = "float16" if device == "cuda" else "int8"

        return device, compute_type

    def load(self):
        """Load Faster-Whisper on first use. Raises RuntimeError with clear context."""
        if self._model is not None:
            return self._model

        with self._lock:
            if self._model is not None:
                return self._model

            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                msg = (
                    "faster-whisper is not installed. Run "
                    "`pip install -r backend/requirements.txt`."
                )
                self.load_error = msg
                raise RuntimeError(msg) from exc

            device, compute_type = self._resolve_runtime()
            logger.info(
                "Loading Faster-Whisper model '%s' (device=%s, compute_type=%s)...",
                self.model_size,
                device,
                compute_type,
            )

            try:
                model = WhisperModel(
                    self.model_size, device=device, compute_type=compute_type
                )
            except Exception as exc:
                # Fall back to CPU/int8 only when device was auto-selected
                if self.requested_device.lower() == "auto" and device == "cuda":
                    logger.warning(
                        "CUDA initialization failed (%s). Falling back to CPU int8.",
                        exc,
                    )
                    device, compute_type = "cpu", "int8"
                    try:
                        model = WhisperModel(
                            self.model_size, device=device, compute_type=compute_type
                        )
                    except Exception as cpu_exc:
                        msg = (
                            f"Failed to load Whisper model '{self.model_size}' "
                            f"on CUDA and CPU: {cpu_exc}"
                        )
                        self.load_error = msg
                        raise RuntimeError(msg) from cpu_exc
                else:
                    msg = (
                        f"Failed to load Whisper model '{self.model_size}' "
                        f"(device={device}, compute_type={compute_type}): {exc}"
                    )
                    self.load_error = msg
                    raise RuntimeError(msg) from exc

            self.device = device
            self.compute_type = compute_type
            self.load_error = None
            self._model = model
            logger.info("Faster-Whisper loaded successfully.")
            return self._model

    def unload(self) -> None:
        with self._lock:
            self._model = None

    @staticmethod
    def pcm_bytes_to_float32(pcm_bytes: bytes) -> np.ndarray:
        """Convert signed 16-bit mono PCM bytes to float32 in [-1.0, 1.0]."""
        if not pcm_bytes:
            return np.empty(0, dtype=np.float32)
        if len(pcm_bytes) % 2 != 0:
            logger.warning("Odd PCM byte length (%d); dropping trailing byte.", len(pcm_bytes))
            pcm_bytes = pcm_bytes[:-1]
        if not pcm_bytes:
            return np.empty(0, dtype=np.float32)
        return np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0

    @staticmethod
    def _is_likely_hallucination(segment) -> bool:
        no_speech = float(getattr(segment, "no_speech_prob", 0.0) or 0.0)
        avg_logprob = float(getattr(segment, "avg_logprob", 0.0) or 0.0)
        compression = float(getattr(segment, "compression_ratio", 0.0) or 0.0)
        if compression > COMPRESSION_RATIO_THRESHOLD:
            return True
        if no_speech > NO_SPEECH_PROB_THRESHOLD and avg_logprob < AVG_LOGPROB_THRESHOLD:
            return True
        return False

    def transcribe(
        self,
        pcm_bytes: bytes,
        use_vad_filter: bool = False,
        language: str | None = None,
    ) -> tuple[str, str]:
        """Return (transcribed_text, detected_language_code)."""
        audio = self.pcm_bytes_to_float32(pcm_bytes)
        if audio.size == 0:
            return "", ""

        model = self.load()
        kwargs: dict = {
            "beam_size": 1,
            "vad_filter": use_vad_filter,
        }
        if use_vad_filter:
            kwargs["vad_parameters"] = {"min_silence_duration_ms": 400}
        if language:
            kwargs["language"] = language

        try:
            segments, info = model.transcribe(audio, **kwargs)
            parts: list[str] = []
            for seg in segments:
                if self._is_likely_hallucination(seg):
                    logger.debug("Dropped likely Whisper hallucination: %r", seg.text)
                    continue
                cleaned = seg.text.strip()
                if cleaned:
                    parts.append(cleaned)
        except Exception as exc:
            logger.exception("Whisper transcription failed.")
            raise RuntimeError(f"Speech recognition failed: {exc}") from exc

        text = " ".join(parts).strip()
        detected = getattr(info, "language", "") or ""
        return text, detected
