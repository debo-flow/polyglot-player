def test_health_endpoint_ok_without_models(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in ("ok", "degraded")
    assert "model" in body
    assert "device" in body
    assert "hf_token_configured" in body
    assert set(body["models"].keys()) == {"stt", "translator", "vad"}


def test_health_endpoint_reports_model_error(client, monkeypatch):
    from backend import main as main_mod

    monkeypatch.setattr(main_mod.models.stt, "load_error", "simulated error")
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["models"]["stt"]["error"] == "simulated error"
