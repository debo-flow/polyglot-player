import logging
import re
import edge_tts
from edge_tts.exceptions import NoAudioReceived

logger = logging.getLogger("livedub.tts")

VOICES = {
    "hi": "hi-IN-SwaraNeural",
    "bn": "bn-IN-TanishaaNeural",
    "en": "en-IN-NeerjaNeural",
}

async def synthesize_speech(text: str, lang: str) -> bytes:
    # Skip empty or punctuation/symbol-only strings (e.g. "...", "♪")
    cleaned = re.sub(r"[^\w\s]", "", text, flags=re.UNICODE).strip()
    if not cleaned:
        return b""

    voice = VOICES.get(lang, VOICES["en"])
    try:
        communicate = edge_tts.Communicate(text, voice, rate="+10%")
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
