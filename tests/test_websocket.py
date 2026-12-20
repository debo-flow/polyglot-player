import base64
import json

from backend import main as main_mod


class FakeVAD:
    """Triggers start on frame 0 and end on frame 20 (>= 0.6s speech)."""

    def __init__(self):
        self.count = 0

    def __call__(self, audio_chunk, return_seconds=False):
        idx = self.count
        self.count += 1
        if idx == 0:
            return {"start": 0}
        if idx == 20:
            return {"end": 0}
        return None

    def reset_states(self):
        self.count = 0


def test_websocket_rejects_invalid_target(client):
    with client.websocket_connect("/ws?target=fr") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "error"
        assert msg["code"] == "invalid_target"


def test_websocket_config_ack_and_invalid_json(client, monkeypatch):
    monkeypatch.setattr(
        main_mod.models, "create_vad_iterator", lambda: (FakeVAD(), None)
    )
    with client.websocket_connect("/ws?target=bn&dub=true") as ws:
        ws.send_text("not-valid-json")
        err = ws.receive_json()
        assert err["type"] == "error"
        assert err["code"] == "invalid_json"

        ws.send_text(
            json.dumps(
                {
                    "type": "config",
                    "target": "hi",
                    "voice": "hi-IN-MadhurNeural",
                    "rate": "+20%",
                    "dub": False,
                }
            )
        )
        ack = ws.receive_json()
        assert ack["type"] == "config_ack"
        assert ack["config"]["target"] == "hi"
        assert ack["config"]["voice"] == "hi-IN-MadhurNeural"
        assert ack["config"]["rate"] == "+20%"
        assert ack["config"]["dub"] is False


def test_websocket_audio_pipeline_end_to_end_mocked(client, monkeypatch):
    monkeypatch.setattr(
        main_mod.models, "create_vad_iterator", lambda: (FakeVAD(), None)
    )
    monkeypatch.setattr(
        main_mod.models.stt,
        "transcribe",
        lambda pcm, use_vad_filter=False: ("Welcome", "en"),
    )
    monkeypatch.setattr(
        main_mod.models.translator,
        "translate",
        lambda text, src, tgt: "স্বাগতম",
    )

    async def fake_tts(text, lang, voice=None, rate=None):
        return b"FAKE_MP3", None

    monkeypatch.setattr(main_mod, "synthesize_speech_with_status", fake_tts)

    with client.websocket_connect("/ws?target=bn&dub=true") as ws:
        # 21 frames * 512 samples * 2 bytes = 21,504 bytes (> 0.6s)
        ws.send_bytes(b"\x00\x00" * 512 * 21)
        result = ws.receive_json()
        assert result["type"] == "caption"
        assert result["original"] == "Welcome"
        assert result["caption"] == "স্বাগতম"
        assert base64.b64decode(result["audio_b64"]) == b"FAKE_MP3"
