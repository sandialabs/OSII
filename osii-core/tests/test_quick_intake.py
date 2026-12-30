from osii.configuration import load_models_config, save_models_config
from osii.domain.processing import quick_intake


def test_distinct_language_defaults_are_verified_without_rewriting(client, temp_osii_root, monkeypatch):
    settings = {
        "version": 1,
        "defaults": {"chat": "chat", "synthesis": "writer"},
        "models": {
            alias: {"type": "openai-compatible", "base_url": "http://example.invalid/v1",
                    "model": alias, "enabled": True, "capabilities": [role], "api_key_env": "TEST_MODEL_KEY"}
            for alias, role in [("chat", "chat"), ("writer", "synthesis")]
        },
    }
    monkeypatch.setenv("TEST_MODEL_KEY", "synthetic-credential-old")
    save_models_config(settings)
    calls = []

    def probe(url, protocol, key, model, capability):
        calls.append((model, capability))
        return {"ok": True}

    monkeypatch.setattr(quick_intake, "probe_model", probe)
    assert client.get("/api/intake/quick-start").json()["language"]["state"] == "needs_test"
    assert calls == []
    assert client.post("/api/intake/quick-start/check/language").json()["language"]["state"] == "ready"
    assert calls == [("chat", "chat"), ("writer", "chat")]
    assert load_models_config(temp_osii_root)["defaults"] == settings["defaults"]
    monkeypatch.setenv("TEST_MODEL_KEY", "synthetic-credential-new")
    assert client.get("/api/intake/quick-start").json()["language"]["state"] == "needs_test"
    assert "synthetic-credential" not in (temp_osii_root / "state/quick-intake.json").read_text()


def test_bundled_embeddings_verify_automatically_and_defer_to_saved_config(client, temp_osii_root, monkeypatch):
    from osii.domain.processing import capability_readiness

    monkeypatch.setenv("OSII_DEFAULT_EMBEDDER", "bundled.embeddinggemma")
    monkeypatch.setenv("EMBEDDING_MODEL", "embeddinggemma")
    monkeypatch.setenv("OSII_BUNDLED_EMBEDDER_URL", "http://127.0.0.1:9031")
    save_models_config({"version": 1, "defaults": {}, "models": {}})
    monkeypatch.setattr(capability_readiness, "embedding_readiness", lambda root: {"available": True})
    quick_intake.check_bundled_at_startup(temp_osii_root)

    state = client.get("/api/intake/quick-start").json()
    assert state["embedding"] == {"state": "ready", "models": ["embeddinggemma"], "bundled": True, "detail": None}
    assert state["language"]["state"] == "needs_connection" and state["ready"]
    assert state["flow_id"] == "quick-start:embedding"

    save_models_config({
        "version": 1, "defaults": {"embedding": "custom"},
        "models": {"custom": {"type": "openai-compatible", "base_url": "http://example.invalid/v1",
                              "model": "custom-vectors", "enabled": True, "capabilities": ["embedding"]}},
    })
    state = client.get("/api/intake/quick-start").json()
    assert state["embedding"]["state"] == "needs_test" and not state["embedding"]["bundled"]


def test_simple_intake_uses_only_verified_roles_and_rechecks_before_queueing(client, temp_osii_root, monkeypatch):
    from osii.domain.processing.flows import flow_payload, resolve_requested_flow

    monkeypatch.setattr(quick_intake, "probe_model", lambda *args, **kwargs: {"ok": True})
    save_models_config({"version": 1, "defaults": {}, "models": {}})
    endpoint = "http://example.invalid/v1"
    result = client.post("/api/intake/quick-start/connect", json={
        "role": "language", "model": "writer", "protocol": "ollama", "endpoint": endpoint,
    }).json()
    assert result["ready"] and result["flow_id"] == "quick-start:language"
    language = flow_payload(resolve_requested_flow(temp_osii_root, result["flow_id"]))
    assert language["synthesizer_name"] == "ollama.synthesizer"
    assert not language["build_embeddings"]
    settings = load_models_config(temp_osii_root)
    settings["models"][settings["defaults"]["chat"]]["model"] = "new-writer"
    save_models_config(settings)
    rejected = client.post("/api/runs", json={"processing_flow_id": result["flow_id"], "queue_paths": ["test.txt"]})
    assert rejected.status_code == 409
    result = client.post("/api/intake/quick-start/connect", json={
        "role": "embedding", "model": "vectors", "protocol": "ollama", "endpoint": endpoint,
    }).json()
    assert result["ready"] and result["flow_id"] == "quick-start:embedding"
    search = flow_payload(resolve_requested_flow(temp_osii_root, result["flow_id"]))
    assert search["build_embeddings"] and search["synthesizer_name"] is None


def test_switch_only_search_to_an_existing_model_and_share_explicit_checks(client, temp_osii_root, monkeypatch):
    remote = {"type": "openai-compatible", "base_url": "https://example.invalid/v1", "api_key_env": "TEST_MODEL_KEY",
              "enabled": True}
    monkeypatch.setenv("TEST_MODEL_KEY", "synthetic-credential")
    save_models_config({
        "version": 1, "defaults": {"chat": "gateway", "synthesis": "gateway", "embedding": "offline"},
        "models": {
            "offline": {"type": "ollama-local", "base_url": "http://localhost:1234",
                        "model": "offline-model", "enabled": True, "capabilities": ["embedding"]},
            "gateway": {**remote, "model": "writer", "capabilities": ["chat", "synthesis"]},
            "gateway-embedding": {**remote, "model": "vectors", "capabilities": ["embedding"]},
        },
    })
    original = load_models_config(temp_osii_root)
    monkeypatch.setattr(quick_intake, "probe_model", lambda *args, **kwargs: {"ok": args[3] != "invalid"})
    verify = "/api/admin/model-providers/gateway/test-model"
    assert client.post(verify, json={"model": "other", "capability": "chat"}).json()["ok"]
    assert not client.get("/api/intake/quick-start").json()["ready"]
    assert client.post(verify, json={"model": "writer", "capability": "chat"}).json()["ok"]
    connect = "/api/intake/quick-start/connect"
    choice = {"provider_id": "gateway", "role": "embedding"}
    assert client.post(connect, json={**choice, "model": "invalid"}).status_code == 422
    assert load_models_config(temp_osii_root) == original
    result = client.post(connect, json={**choice, "model": "vectors"}).json()
    assert result["flow_id"] == "quick-start"
    assert result["language"]["state"] == result["embedding"]["state"] == "ready"
    updated = load_models_config(temp_osii_root)
    assert updated["models"] == original["models"]
    assert updated["defaults"] == {**original["defaults"], "embedding": "gateway-embedding"}
