import asyncio
import base64
import json
import logging
import os
import numpy as np
import torch
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from silero_vad import load_silero_vad, VADIterator

from stt import SpeechRecognizer
from translator import IndicTranslator
from tts import synthesize_speech

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("livedub.server")

MODEL_SIZE = os.getenv("WHISPER_MODEL", "small")

app = FastAPI(title="Polyglot Player Backend")
stt = SpeechRecognizer(model_size=MODEL_SIZE)
translator = IndicTranslator()

SAMPLE_RATE = 16000
FRAME_SAMPLES = 512                  # 32ms per Silero VAD frame at 16kHz
FRAME_BYTES = FRAME_SAMPLES * 2      # 16-bit signed PCM = 2 bytes/sample
MIN_SPEECH_BYTES = int(SAMPLE_RATE * 2 * 0.6)   # Ignore bursts < 0.6s
MAX_SPEECH_BYTES = int(SAMPLE_RATE * 2 * 6.0)   # Force-flush long monologues at 6s
MAX_QUEUE_SIZE = 3                              # Drop oldest chunk if backlog > 3


@app.get("/health")
async def health_check():
    return {
        "status": "ok",
        "model": MODEL_SIZE,
        "device": "cuda" if torch.cuda.is_available() else "cpu",
    }


def enqueue_latest(queue: asyncio.Queue, item: bytes) -> None:
    """Push newest utterance; drop oldest if worker is falling behind."""
    if queue.full():
        try:
            queue.get_nowait()
            queue.task_done()
            logger.warning("Worker lagging — dropped stale audio chunk.")
        except asyncio.QueueEmpty:
            pass
    queue.put_nowait(item)


@app.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    target: str = "hi",
    dub: bool = True,
    voice: str = "",
    rate: str = "+10%",
):
    await websocket.accept()

    # Mutable live session config (updated without restarting the WebSocket)
    config = {
        "target": target,
        "dub": dub,
        "voice": voice,
        "rate": rate,
    }
    logger.info("Client connected (%s)", config)

    vad_model = load_silero_vad()
    vad_iterator = VADIterator(
        vad_model,
        sampling_rate=SAMPLE_RATE,
        threshold=0.5,
        min_silence_duration_ms=500,
    )

    utterance_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=MAX_QUEUE_SIZE)

    async def reader_task():
        raw_buffer = bytearray()
        speech_buffer = bytearray()
        in_speech = False

        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                raise WebSocketDisconnect()

            # Handle live JSON control updates
            text_payload = message.get("text")
            if text_payload:
                try:
                    payload = json.loads(text_payload)
                    if payload.get("type") == "config":
                        if payload.get("target") in ("hi", "bn", "en"):
                            config["target"] = payload["target"]
                        if isinstance(payload.get("dub"), bool):
                            config["dub"] = payload["dub"]
                        if isinstance(payload.get("voice"), str):
                            config["voice"] = payload["voice"]
                        if isinstance(payload.get("rate"), str):
                            config["rate"] = payload["rate"]
                        logger.info("Live config updated: %s", config)
                except json.JSONDecodeError:
                    logger.warning("Ignored invalid JSON control frame.")
                continue

            # Handle binary 16kHz PCM audio frames
            data = message.get("bytes")
            if not data:
                continue

            raw_buffer.extend(data)

            while len(raw_buffer) >= FRAME_BYTES:
                frame_bytes = bytes(raw_buffer[:FRAME_BYTES])
                del raw_buffer[:FRAME_BYTES]

                audio_float = (
                    np.frombuffer(frame_bytes, dtype=np.int16).astype(np.float32) / 32768.0
                )
                vad_event = vad_iterator(torch.from_numpy(audio_float), return_seconds=False)

                if vad_event and "start" in vad_event:
                    in_speech = True
                    speech_buffer.clear()

                if in_speech:
                    speech_buffer.extend(frame_bytes)

                hit_end = bool(vad_event and "end" in vad_event)
                hit_max = len(speech_buffer) >= MAX_SPEECH_BYTES

                if in_speech and (hit_end or hit_max):
                    if len(speech_buffer) >= MIN_SPEECH_BYTES:
                        enqueue_latest(utterance_queue, bytes(speech_buffer))
                    speech_buffer.clear()
                    if hit_end:
                        in_speech = False
                        vad_iterator.reset_states()

    async def worker_task():
        while True:
            pcm_chunk = await utterance_queue.get()
            try:
                # Snapshot current live config for this utterance
                cur_target = config["target"]
                cur_dub = config["dub"]
                cur_voice = config["voice"]
                cur_rate = config["rate"]

                text, src_lang = await asyncio.to_thread(stt.transcribe, pcm_chunk)
                if not text:
                    continue

                translated = await asyncio.to_thread(
                    translator.translate, text, src_lang, cur_target
                )
                if not translated:
                    continue

                audio_b64 = ""
                if cur_dub:
                    mp3_bytes = await synthesize_speech(
                        translated, cur_target, voice=cur_voice, rate=cur_rate
                    )
                    if mp3_bytes:
                        audio_b64 = base64.b64encode(mp3_bytes).decode("utf-8")

                await websocket.send_json({
                    "original": text,
                    "caption": translated,
                    "audio_b64": audio_b64,
                })
            except Exception as exc:
                logger.error("Pipeline error: %s", exc)
            finally:
                utterance_queue.task_done()

    reader = asyncio.create_task(reader_task())
    worker = asyncio.create_task(worker_task())

    try:
        done, _ = await asyncio.wait(
            {reader, worker}, return_when=asyncio.FIRST_EXCEPTION
        )
        for task in done:
            if not task.cancelled() and task.exception():
                if not isinstance(task.exception(), WebSocketDisconnect):
                    logger.error("Task failed: %s", task.exception())
    except WebSocketDisconnect:
        pass
    finally:
        reader.cancel()
        worker.cancel()
        await asyncio.gather(reader, worker, return_exceptions=True)
        logger.info("Client disconnected and cleaned up.")
