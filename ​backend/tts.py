import asyncio
import logging
import os
import re
import unicodedata

logger = logging.getLogger("polyglot.tts")

ALLOWED_TARGETS = ("hi", "bn", "en")

DEFAULT_VOICES = {
    "hi": "hi-IN-SwaraNeural",
    "bn": "bn-IN-TanishaaNeural",
    "en": "en-IN-NeerjaNeural",
}

ALLOWED_VOICES = {
    # Hindi
    "hi-IN-SwaraNeural",
    "hi-IN-MadhurNeural",
    # Bengali (India & Bangladesh)
    "bn-IN-TanishaaNeural",
    "bn-IN-BashkarNeural",
    "bn-BD-NabanitaNeural",
    "bn-BD-PradeepNeural",
    # English (India & US)
    "en-IN-NeerjaNeural",
    "en-IN-PrabhatNeural",
    "en-US-AriaNeural",
    "en-US-GuyNeural",
}

RATE_PATTERN = re.compile(r"^([+-]?)(\d{1,3})%$")
DEFAULT_RATE = "+10%"
DEFAULT_TTS_TIMEOUT_SEC = float(os.getenv("TTS_TIMEOUT_SEC", "15.0"))

try:
    import edge_tts
    from edge_tts.exceptions import NoAudioReceived
except ImportError:
    edge_tts = None
    NoAudioReceived = Exception


def resolve_voice(lang: str, voice: str | None) -> str:
    if voice and voice in ALLOWED_VOICES:
        return voice
    return DEFAULT_VOICES.get(lang, DEFAULT_VOICES["en"])


def resolve_rate(rate: str | None) -> str:
    if not rate:
        return DEFAULT_RATE
    match = RATE_PATTERN.match(rate.strip())
    if not match:
        return DEFAULT_RATE
    sign, digits = match.group(1), match.group(2)
    value = int(digits) * (-1 if sign == "-" else 1)
    if value < -50 or value > 100:
        return DEFAULT_RATE
    return f"+{value}%" if value >= 0 else f"{value}%"


def has_speakable_text(text: str) -> bool:
    """Return True if text contains at least one Unicode letter or number."""
    return any(unicodedata.category(ch)[0] in ("L", "N") for ch in (text or ""))


async def _collect_tts_audio(text: str, voice: str, rate: str) -> bytes:
    communicate = edge_tts.Communicate(text, voice, rate=rate)
    audio_chunks = bytearray()
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio" and chunk.get("data"):
            audio_chunks.extend(chunk["data"])
    return bytes(audio_chunks)


async def synthesize_speech_with_status(
    text: str,
    lang: str,
    voice: str | None = None,
    rate: str | None = DEFAULT_RATE,
    timeout_sec: float = DEFAULT_TTS_TIMEOUT_SEC,
) -> tuple[bytes, str | None]:
    """Synthesize speech and return (mp3_bytes, error_message_or_none)."""
    if not has_speakable_text(text):
        return b"", None

    if edge_tts is None:
        msg = "edge-tts is not installed. Run `pip install -r backend/requirements.txt`."
        logger.error(msg)
        return b"", msg

    selected_voice = resolve_voice(lang, voice)
    selected_rate = resolve_rate(rate)

    try:
        audio = await asyncio.wait_for(
            _collect_tts_audio(text, selected_voice, selected_rate),
            timeout=timeout_sec,
        )
        if not audio:
            msg = f"edge-tts returned empty audio for voice {selected_voice}."
            logger.warning(msg)
            return b"", msg
        return audio, None
    except asyncio.TimeoutError:
        msg = f"TTS timed out after {timeout_sec:.1f}s ({selected_voice})."
        logger.warning(msg)
        return b"", msg
    except NoAudioReceived:
        msg = f"edge-tts received no audio for text: {text!r}"
        logger.warning(msg)
        return b"", msg
    except Exception as exc:
        msg = f"TTS synthesis failed ({selected_voice}): {exc}"
        logger.error(msg)
        return b"", msg


async def synthesize_speech(
    text: str,
    lang: str,
    voice: str | None = None,
    rate: str | None = DEFAULT_RATE,
) -> bytes:
    """Backward-compatible wrapper returning MP3 bytes only."""
    audio, _ = await synthesize_speech_with_status(text, lang, voice=voice, rate=rate)
    return audio
