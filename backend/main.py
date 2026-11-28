import asyncio
import base64
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from stt import SpeechRecognizer
from translator import IndicTranslator
from tts import synthesize_speech

app = FastAPI()
stt = SpeechRecognizer(model_size="small")
translator = IndicTranslator()

# 16,000 samples/sec * 2 bytes (int16) * 2.5 seconds
CHUNK_BYTES = 16000 * 2 * 2.5

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, target: str = "hi", dub: bool = True):
    await websocket.accept()
    buffer = bytearray()

    try:
        while True:
            data = await websocket.receive_bytes()
            buffer.extend(data)

            if len(buffer) >= CHUNK_BYTES:
                pcm_chunk = bytes(buffer)
                buffer.clear()

                # Run blocking ML models in background threads
                text, src_lang = await asyncio.to_thread(stt.transcribe, pcm_chunk)
                if not text:
                    continue

                translated = await asyncio.to_thread(
                    translator.translate, text, src_lang, target
                )

                audio_b64 = ""
                if dub and translated:
                    mp3_bytes = await synthesize_speech(translated, target)
                    audio_b64 = base64.b64encode(mp3_bytes).decode("utf-8")

                await websocket.send_json({
                    "original": text,
                    "caption": translated,
                    "audio_b64": audio_b64,
                })
    except WebSocketDisconnect:
        print("Client disconnected.")
