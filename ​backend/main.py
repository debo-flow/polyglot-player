import asyncio
import base64
import collections
import json
import logging
import os
from contextlib import asynccontextmanager

import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from starlette.websockets import WebSocketState

try:
    from .stt import SpeechRecognizer
    from .translator import IndicTranslator
    from .tts import (
        ALLOWED_TARGETS,
        DEFAULT_RATE,
        resolve_rate,
        resolve_voice,
        synthesize_speech_with_status,
    )
except ImportError:
    from stt import SpeechRecognizer
    from translator import IndicTranslator
    from tts import (
        ALLOWED_TARGETS,
        DEFAULT_RATE,
        resolve_rate,
        resolve_voice,
        synthesize_speech_with_status,
    )

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("polyglot.server")

MODEL_SIZE = os.getenv("WHISPER_MODEL", "small").strip()
SKIP_MODEL_LOAD = os.getenv("POLYGLOT_SKIP_MODEL_LOAD", "0") == "1"
LAZY_LOAD = os.getenv("POLYGLOT_LAZY_LOAD", "1") == "1"

SAMPLE_RATE = 16000
FRAME_SAMPLES = 512                              # 32ms per Silero VAD frame at 16kHz
FRAME_BYTES = FRAME_SAMPLES * 2                  # 16-bit signed PCM = 2 bytes/sample
PRE_ROLL_FRAMES = 10                             # ~320ms pre-roll keeps first syllable
MIN_SPEECH_BYTES = int(SAMPLE_RATE * 2 * 0.6)    # Ignore bursts < 0.6s
MAX_SPEECH_BYTES = int(SAMPLE_RATE * 2 * 6.0)    # Force-flush long monologues at 6s
MAX_QUEUE_SIZE = 3                               # Drop oldest chunk if backlog > 3
MAX_WS_FRAME_BYTES = 1024 * 1024                 # 1 MB per incoming WS frame
MAX_RAW_BUFFER_BYTES = SAMPLE_RATE * 2 * 10      # 10s cap on unread PCM buffer


def detect_device() -> str:
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


def build_cors_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "*").strip()
    if not raw or raw == "*":
        return ["*"]
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


class ModelManager:
    """Controlled lifecycle wrapper preventing fatal import-time model crashes."""

    def __init__(self, model_size: str):
        self.model_size = model_size
        self.stt = SpeechRecognizer(model_size=model_size)
        self.translator = IndicTranslator()
        self.vad_state = "unloaded"
        self.vad_error: str | None = None

    def ensure_stt(self):
        return self.stt.load()

    def create_vad_iterator(self):
        try:
            import torch
            from silero_vad import VADIterator, load_silero_vad
        except ImportError as exc:
            msg = (
                "silero-vad or torch is not installed. Run "
                "`pip install -r backend/requirements.txt`."
            )
            self.vad_state = "error"
            self.vad_error = msg
            raise RuntimeError(msg) from exc

        try:
            # Per-connection model instance avoids RNN hidden-state collisions
            vad_model = load_silero_vad()
            vad_iter = VADIterator(
                vad_model,
                sampling_rate=SAMPLE_RATE,
                threshold=0.5,
                min_silence_duration_ms=500,
            )
            self.vad_state = "loaded"
            self.vad_error = None
            return vad_iter, torch
        except Exception as exc:
            msg = f"Failed to initialize Silero VAD: {exc}"
            self.vad_state = "error"
            self.vad_error = msg
            raise RuntimeError(msg) from exc

    def preload(self) -> None:
        if SKIP_MODEL_LOAD:
            logger.info("POLYGLOT_SKIP_MODEL_LOAD=1; skipping startup preload.")
            return
        try:
            self.ensure_stt()
        except Exception as exc:
            logger.error("STT preload failed (server stays online): %s", exc)
        try:
            self.create_vad_iterator()
        except Exception as exc:
            logger.error("VAD preload failed (server stays online): %s", exc)

    def shutdown(self) -> None:
        self.stt.unload()
        self.translator.unload()
        logger.info("Released cached AI model resources.")

    def status_snapshot(self) -> dict:
        stt_state = (
            "loaded"
            if self.stt.is_loaded
            else ("error" if self.stt.load_error else "unloaded")
        )
        tr_state = (
            "loaded"
            if self.translator.is_loaded
            else ("error" if self.translator.load_error else "unloaded")
        )
        has_error = any(
            err is not None
            for err in (self.stt.load_error, self.translator.load_error, self.vad_error)
        )
        return {
            "status": "degraded" if has_error else "ok",
            "model": self.model_size,
            "device": self.stt.device or detect_device(),
            "hf_token_configured": bool(
                os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_HUB_TOKEN")
            ),
            "models": {
                "stt": {"state": stt_state, "error": self.stt.load_error},
                "translator": {
                    "state": tr_state,
                    "error": self.translator.load_error,
                },
                "vad": {"state": self.vad_state, "error": self.vad_error},
            },
        }


models = ModelManager(model_size=MODEL_SIZE)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not LAZY_LOAD and not SKIP_MODEL_LOAD:
        await asyncio.to_thread(models.preload)
    else:
        logger.info(
            "Startup complete (lazy_load=%s, skip_model_load=%s).",
            LAZY_LOAD,
            SKIP_MODEL_LOAD,
        )
    try:
        yield
    finally:
        models.shutdown()


app = FastAPI(title="Polyglot Player Backend", lifespan=lifespan)

cors_origins = build_cors_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=(cors_origins != ["*"]),
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/health")
async def health_check():
    return models.status_snapshot()


def enqueue_latest(queue: asyncio.Queue, item: bytes) -> bool:
    """Push newest utterance; drop oldest if worker lags. Returns True if dropped."""
    dropped = False
    if queue.full():
        try:
            queue.get_nowait()
            queue.task_done()
            dropped = True
            logger.warning("Worker lagging; dropped stale audio chunk.")
        except asyncio.QueueEmpty:
            pass
    queue.put_nowait(item)
    return dropped


async def safe_send_json(websocket: WebSocket, payload: dict) -> bool:
    """Send JSON if WebSocket is still connected; return False when closed."""
    if websocket.client_state != WebSocketState.CONNECTED:
        return False
    try:
        await websocket.send_json(payload)
        return True
    except (WebSocketDisconnect, RuntimeError):
        return False


@app.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    target: str = "hi",
    dub: bool = True,
    voice: str = "",
    rate: str = DEFAULT_RATE,
):
    await websocket.accept()

    if target not in ALLOWED_TARGETS:
        await safe_send_json(
            websocket,
            {
                "type": "error",
                "code": "invalid_target",
                "message": f"Unsupported target language {target!r}. Use hi, bn, or en.",
            },
        )
        await websocket.close(code=1008, reason="Unsupported target language")
        return

    config = {
        "target": target,
        "dub": bool(dub),
        "voice": resolve_voice(target, voice) if voice else "",
        "rate": resolve_rate(rate),
    }
    logger.info("Client connected (%s)", config)

    try:
        vad_iterator, torch_mod = await asyncio.to_thread(models.create_vad_iterator)
    except Exception as exc:
        logger.error("VAD initialization failed for session: %s", exc)
        await safe_send_json(
            websocket,
            {"type": "error", "code": "vad_init_error", "message": str(exc)},
        )
        await websocket.close(code=1011, reason="VAD initialization failed")
        return

    utterance_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=MAX_QUEUE_SIZE)

    async def reader_task():
        raw_buffer = bytearray()
        speech_buffer = bytearray()
        pre_roll: collections.deque[bytes] = collections.deque(maxlen=PRE_ROLL_FRAMES)
        in_speech = False

        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                raise WebSocketDisconnect()

            text_payload = message.get("text")
            if text_payload is not None:
                try:
                    payload = json.loads(text_payload)
                except json.JSONDecodeError:
                    await safe_send_json(
                        websocket,
                        {
                            "type": "error",
                            "code": "invalid_json",
                            "message": "Control message must be valid JSON.",
                        },
                    )
                    continue

                if not isinstance(payload, dict) or payload.get("type") != "config":
                    await safe_send_json(
                        websocket,
                        {
                            "type": "error",
                            "code": "invalid_message",
                            "message": "Unsupported control message type.",
                        },
                    )
                    continue

                new_target = payload.get("target")
                if new_target is not None:
                    if new_target in ALLOWED_TARGETS:
                        config["target"] = new_target
                    else:
                        await safe_send_json(
                            websocket,
                            {
                                "type": "error",
                                "code": "invalid_target",
                                "message": f"Unsupported target language {new_target!r}.",
                            },
                        )
                        continue
                if isinstance(payload.get("dub"), bool):
                    config["dub"] = payload["dub"]
                if isinstance(payload.get("voice"), str):
                    config["voice"] = (
                        resolve_voice(config["target"], payload["voice"])
                        if payload["voice"]
                        else ""
                    )
                if isinstance(payload.get("rate"), str):
                    config["rate"] = resolve_rate(payload["rate"])

                logger.info("Live config updated: %s", config)
                await safe_send_json(
                    websocket, {"type": "config_ack", "config": dict(config)}
                )
                continue

            data = message.get("bytes")
            if not data:
                continue
            if len(data) > MAX_WS_FRAME_BYTES:
                logger.warning("Dropped oversized binary frame (%d bytes).", len(data))
                continue

            raw_buffer.extend(data)
            if len(raw_buffer) > MAX_RAW_BUFFER_BYTES:
                overflow = len(raw_buffer) - MAX_RAW_BUFFER_BYTES
                # Keep byte alignment to 2-byte int16 samples
                overflow += overflow % 2
                del raw_buffer[:overflow]
                logger.warning("Raw PCM buffer overflow; discarded %d bytes.", overflow)

            while len(raw_buffer) >= FRAME_BYTES:
                frame_bytes = bytes(raw_buffer[:FRAME_BYTES])
                del raw_buffer[:FRAME_BYTES]

                audio_float = (
                    np.frombuffer(frame_bytes, dtype=np.int16).astype(np.float32)
                    / 32768.0
                )
                vad_input = (
                    torch_mod.from_numpy(audio_float)
                    if torch_mod is not None
                    else audio_float
                )
                vad_event = vad_iterator(vad_input, return_seconds=False)

                if vad_event and "start" in vad_event:
                    in_speech = True
                    speech_buffer.clear()
                    for past_frame in pre_roll:
                        speech_buffer.extend(past_frame)
                    pre_roll.clear()

                if in_speech:
                    speech_buffer.extend(frame_bytes)
                else:
                    pre_roll.append(frame_bytes)

                hit_end = bool(vad_event and "end" in vad_event)
                hit_max = len(speech_buffer) >= MAX_SPEECH_BYTES

                if in_speech and (hit_end or hit_max):
                    if len(speech_buffer) >= MIN_SPEECH_BYTES:
                        enqueue_latest(utterance_queue, bytes(speech_buffer))
                    speech_buffer.clear()
                    if hit_end:
                        in_speech = False
                        if hasattr(vad_iterator, "reset_states"):
                            vad_iterator.reset_states()

    async def worker_task():
        while True:
            pcm_chunk = await utterance_queue.get()
            try:
                cur_target = config["target"]
                cur_dub = config["dub"]
                cur_voice = config["voice"]
                cur_rate = config["rate"]

                text, src_lang = await asyncio.to_thread(
                    models.stt.transcribe, pcm_chunk, False
                )
                if not text:
                    continue

                translated = await asyncio.to_thread(
                    models.translator.translate, text, src_lang, cur_target
                )
                if not translated:
                    continue

                audio_b64 = ""
                tts_error = None
                if cur_dub:
                    mp3_bytes, tts_error = await synthesize_speech_with_status(
                        translated, cur_target, voice=cur_voice, rate=cur_rate
                    )
                    if mp3_bytes:
                        audio_b64 = base64.b64encode(mp3_bytes).decode("utf-8")

                payload = {
                    "type": "caption",
                    "original": text,
                    "caption": translated,
                    "src_lang": src_lang,
                    "target_lang": cur_target,
                    "audio_b64": audio_b64,
                }
                if tts_error:
                    payload["tts_error"] = tts_error

                sent = await safe_send_json(websocket, payload)
                if not sent:
                    break
            except (WebSocketDisconnect, RuntimeError) as exc:
                if isinstance(exc, RuntimeError):
                    logger.error("Pipeline error: %s", exc)
                    sent = await safe_send_json(
                        websocket,
                        {
                            "type": "error",
                            "code": "pipeline_error",
                            "message": str(exc),
                        },
                    )
                    if not sent:
                        break
                else:
                    break
            except Exception as exc:
                logger.exception("Unexpected pipeline failure.")
                sent = await safe_send_json(
                    websocket,
                    {
                        "type": "error",
                        "code": "pipeline_error",
                        "message": str(exc),
                    },
                )
                if not sent:
                    break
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
                exc = task.exception()
                if not isinstance(exc, WebSocketDisconnect):
                    logger.error("WebSocket task failed: %s", exc)
    except WebSocketDisconnect:
        pass
    finally:
        reader.cancel()
        worker.cancel()
        await asyncio.gather(reader, worker, return_exceptions=True)
        if hasattr(vad_iterator, "reset_states"):
            vad_iterator.reset_states()
        logger.info("Client disconnected and resources cleaned up.")
