import json

from osii.configuration import save_models_config
from osii.rag.config import get_chat_settings


def test_chat_api_falls_back_to_extractive(monkeypatch, client, temp_osii_root):
    monkeypatch.setenv("CHAT_PROVIDER", "openai")
    monkeypatch.setenv("CHAT_PROVIDER_CHAIN", "openai,extractive")
    monkeypatch.setattr(
        "osii.rag.service.dashboard_search",
        lambda *_args, **_kwargs: (
            "lexical",
            [{"file_id": "a", "filename": "a.txt", "snippet": "grounded evidence"}],
        ),
    )

    def completion(**kwargs):
        if kwargs["provider"] == "openai":
            raise RuntimeError("provider down")
        return "extractive answer"

    monkeypatch.setattr("osii.rag.service.run_chat_completion", completion)

    response = client.post(
        "/api/chat",
        json={"query": "What?", "scope": {"scope_type": "root"}, "include_trace": True},
    )

    assert response.status_code == 200
    assert response.json()["provider"] == "extractive"
    assert response.json()["fallback_used"] is True
    assert response.json()["retrieval_mode"] == "lexical"
    trace = response.json()["agent_trace"]
    assert trace["chat_calls"] == 1
    assert [s["status"] for s in trace["stages"] if s["kind"] == "generation"] == ["error", "completed"]
    assert trace["stages"][1]["items"][0]["text"] == "grounded evidence"


def test_strategy_guide_covers_every_profile_and_opens_its_source(client):
    catalog = client.get("/api/chat/profiles").json()
    assert {guide["id"] for guide in catalog["guides"]} == {
        "default", *(profile["id"] for profile in catalog["profiles"]),
    }
    sources = {source["id"]: source["path"] for guide in catalog["guides"] for source in guide["sources"]}
    for source_id, path in sources.items():
        result = client.get(f"/api/chat/strategy-source/{source_id}")
        assert result.status_code == 200
        body = result.json()
        assert body["path"] == path
        assert body["source"].splitlines()[body["line"] - 1].lstrip().startswith(("def ", "PROFILES ="))
    assert client.get("/api/chat/strategy-source/config").status_code == 404


def test_saved_openai_provider_uses_bundled_model_bridge(monkeypatch, temp_osii_root):
    provider_path = temp_osii_root / "state" / "model_providers.json"
    provider_path.parent.mkdir(parents=True)
    provider_path.write_text(
        json.dumps(
            [
                {
                    "id": "corporate",
                    "type": "openai",
                    "base_url": "https://models.example.test/v1",
                    "enabled": True,
                    "priority": 10,
                    "chat_model": "meta-llama/Llama-3.1-8B-Instruct",
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("OSII_MODEL_BRIDGE_URL", "http://127.0.0.1:18095")

    settings = get_chat_settings(temp_osii_root)

    assert settings.chat_provider_chain == ("openai", "extractive")
    assert settings.openai_compatible_base_url == "http://127.0.0.1:18095/openai/v1"
    assert settings.openai_chat_model == "meta-llama/Llama-3.1-8B-Instruct"
    assert settings.openai_compatible_api_key == ""


def test_models_yaml_default_drives_chat_without_environment_editing(monkeypatch, temp_osii_root):
    monkeypatch.delenv("CHAT_PROVIDER", raising=False)
    monkeypatch.delenv("CHAT_PROVIDER_CHAIN", raising=False)
    monkeypatch.setenv("OSII_MODEL_BRIDGE_URL", "http://127.0.0.1:18095")
    save_models_config({
        "version": 1,
        "models": {
            "top": {
                "type": "openai-compatible",
                "base_url": "https://models.example.test/v1",
                "api_key_env": "OPENAI_API_KEY",
                "model": "vendor/high-quality-instruct",
                "capabilities": ["chat", "synthesis"],
            }
        },
        "defaults": {"chat": "top", "synthesis": "top"},
    })

    settings = get_chat_settings(temp_osii_root)

    assert settings.chat_provider_chain == ("openai", "extractive")
    assert settings.openai_chat_model == "vendor/high-quality-instruct"
    assert settings.openai_compatible_base_url == "http://127.0.0.1:18095/openai/v1"


def test_disabling_all_saved_providers_selects_extractive_chat(monkeypatch, temp_osii_root):
    provider_path = temp_osii_root / "state" / "model_providers.json"
    provider_path.parent.mkdir(parents=True)
    provider_path.write_text("[]", encoding="utf-8")
    monkeypatch.setenv("CHAT_PROVIDER", "ollama")
    monkeypatch.setenv("CHAT_PROVIDER_CHAIN", "ollama,extractive")

    settings = get_chat_settings(temp_osii_root)

    assert settings.chat_provider_chain == ("extractive",)


def test_chat_health(client):
    response = client.get("/api/chat/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "osii-core-chat"}


def test_chat_api_handles_a_new_empty_catalog(monkeypatch, client):
    monkeypatch.setenv("CHAT_PROVIDER", "extractive")
    monkeypatch.setattr(
        "osii.rag.service.dashboard_search",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError("No valid chunk rows found in chunk manifest: /data/.osii/embeddings/chunks/chunks.jsonl")
        ),
    )

    response = client.post(
        "/api/chat",
        json={"query": "What is indexed?", "scope": {"scope_type": "root"}},
    )

    assert response.status_code == 200
    assert response.json()["provider"] == "extractive"
    assert response.json()["retrieval_mode"] == "empty"
    assert "could not find grounded text" in response.json()["answer"]


def test_chat_passes_collection_scope_to_retrieval(monkeypatch, client):
    seen_scope = None

    def search(_root, **kwargs):
        nonlocal seen_scope
        seen_scope = kwargs["scope"]
        return "lexical", []

    monkeypatch.setenv("CHAT_PROVIDER", "extractive")
    monkeypatch.setattr("osii.rag.service.dashboard_search", search)

    response = client.post(
        "/api/chat",
        json={
            "query": "What changed?",
            "scope": {"scope_type": "collection", "collection_id": "collection-123"},
        },
    )

    assert response.status_code == 200
    assert seen_scope == {
        "scope_type": "collection",
        "folder_id": None,
        "collection_id": "collection-123",
        "file_id": None,
    }
