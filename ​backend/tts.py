import logging
import re
import edge_tts
from edge_tts.exceptions import NoAudioReceived

logger = logging.getLogger("livedub.tts")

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

RATE_PATTERN = re.compile(r"^[+-]\d{1,2}%$")


def resolve_voice(lang: str, voice: str | None) -> str:
    if voice and voice in ALLOWED_VOICES:
        return voice
    return DEFAULT_VOICES.get(lang, DEFAULT_VOICES["en"])


def resolve_rate(rate: str | None) -> str:
    if rate and RATE_PATTERN.match(rate.strip()):
        return rate.strip()
    return "+10%"


async def synthesize_speech(
    text: str,
    lang: str,
    voice: str | None = None,
    rate: str | None = "+10%",
) -> bytes:
    # Skip empty or punctuation/symbol-only strings (e.g. "...", "♪")
    cleaned = re.sub(r"[^\w\s]", "", text, flags=re.UNICODE).strip()
    if not cleaned:
        return b""

    selected_voice = resolve_voice(lang, voice)
    selected_rate = resolve_rate(rate)

    try:
        communicate = edge_tts.Communicate(
            text, selected_voice, rate=selected_rate
        )
        audio_chunks = bytearray()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_chunks.extend(chunk["data"])
        return bytes(audio_chunks)
    except NoAudioReceived:
        logger.warning("edge-tts returned no audio for text: %r", text)
        return b""
    except Exception as exc:
        logger.error("TTS error: %s", exc)
        return b""
