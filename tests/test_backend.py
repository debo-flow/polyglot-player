import asyncio

from backend import main as main_mod


def test_backend_imports_without_loading_models():
    assert main_mod.models.stt.is_loaded is False
    assert main_mod.models.translator.is_loaded is False


def test_enqueue_latest_drops_oldest_when_full():
    queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=2)
    assert main_mod.enqueue_latest(queue, b"a") is False
    assert main_mod.enqueue_latest(queue, b"b") is False
    assert main_mod.enqueue_latest(queue, b"c") is True
    assert queue.get_nowait() == b"b"
    assert queue.get_nowait() == b"c"


def test_build_cors_origins_wildcard_and_csv(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "*")
    assert main_mod.build_cors_origins() == ["*"]
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://a.example, https://b.example")
    assert main_mod.build_cors_origins() == ["https://a.example", "https://b.example"]


def test_status_snapshot_reports_degraded_on_error():
    manager = main_mod.ModelManager(model_size="tiny")
    manager.stt.load_error = "mock failure"
    snap = manager.status_snapshot()
    assert snap["status"] == "degraded"
    assert snap["models"]["stt"]["state"] == "error"
    assert snap["models"]["stt"]["error"] == "mock failure"
