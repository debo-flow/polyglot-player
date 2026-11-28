import edge_tts

VOICES = {
    "hi": "hi-IN-SwaraNeural",
    "bn": "bn-IN-TanishaaNeural",
    "en": "en-IN-NeerjaNeural",
}

async def synthesize_speech(text: str, lang: str) -> bytes:
    voice = VOICES.get(lang, VOICES["en"])
    communicate = edge_tts.Communicate(text, voice, rate="+10%")
    audio_chunks = bytearray()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_chunks.extend(chunk["data"])
    return bytes(audio_chunks)
