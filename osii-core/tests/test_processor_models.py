"""Processor-specific choices must match the actual connections used for work."""

import pytest

from osii.configuration import (
    load_models_config, load_tools_config, resolve_tool_models, save_models_config, save_tools_config,
)
from osii.domain.model_provider_config import active_connection, selected_model
from osii.domain.processing.standalone import embedding_binding
from osii.domain.processor_models import processor_models
from osii.processors.remote import _model_context


def test_intake_defaults_and_wiki_override(client, temp_osii_root, monkeypatch):
    root = temp_osii_root
    monkeypatch.setattr("osii.domain.processing.quick_intake.probe_model", lambda *a, **kw: {"ok": True})
    monkeypatch.setattr("osii.api.processor_admin_routes._cached_descriptor", lambda url: {})
    monkeypatch.setenv("OSII_MODEL_GATEWAY_SECRET", "test-gateway-secret")
    requirements = {"chat": "required", "embedding": "optional"}
    tool = {"kind": "enricher", "processor_id": "fixture.wiki", "model_requirements": requirements,
            "runtime": {"endpoint": "http://wiki.invalid"}, "model_access": {"mode": "gateway"}}
    save_tools_config({"version": 1, "tools": {"my-wiki": tool}})
    save_models_config({"version": 1, "defaults": {}, "models": {}})

    def connect(model, role="language"):
        result = client.post("/api/intake/quick-start/connect", json={
            "role": role, "model": model, "protocol": "ollama", "endpoint": "http://example.invalid",
        })
        assert result.json()["ready"]
        return load_models_config(root)["defaults"]["chat" if role == "language" else role]

    def bindings():
        return _model_context(processor_name="fixture.wiki", descriptor={"model_requirements": requirements},
                              request_id="job-1", osii_root=root)["bindings"]

    url = "/api/admin/processors/fixture.wiki/models"
    first = connect("writer-a")
    assert bindings() == {"chat": first}
    assert selected_model("synthesizer", osii_root=root) == "writer-a"
    search = connect("search", "embedding")
    assert client.put(url, json={"embedding": search}).is_success
    assert client.put(url, json={"chat": first}).is_success
    second = connect("writer-b")
    assert bindings() == {"chat": first, "embedding": search}
    assert selected_model("synthesizer", osii_root=root) == "writer-b"
    assert resolve_tool_models("fixture.metadata", {"chat": "required"}, root) == {"chat": second}
    assert resolve_tool_models("fixture.wiki", requirements, root, {"chat": second})["chat"] == second
    choice = processor_models(root, {})["assignments"]["fixture.wiki"]["chat"]
    assert choice["active"] == first and choice["inherited"] == second
    assert set(choice["choices"]) == {first, second}
    assert client.put(url, json={"chat": search}).status_code == 422
    assert client.put(url, json={"synthesis": second}).status_code == 422
    assert client.put(url, json={"chat": ""}).is_success
    assert bindings() == {"chat": second, "embedding": search}
    saved = load_tools_config(root)["tools"]["my-wiki"]
    assert saved["runtime"] == tool["runtime"]
    assert saved["model_access"]["bindings"] == {"embedding": search}

    # Switching between previously tested connections should not require a second
    # setup. Changing one of those connections still invalidates its own check.
    synthesizer = "/api/admin/processors/ollama.synthesizer/models"
    assert client.put(synthesizer, json={"synthesis": first}).is_success
    assert client.get("/api/intake/quick-start").json()["language"]["state"] == "ready"
    third = connect("writer-c")
    assert active_connection("chat", root)[0] == third
    assert active_connection("synthesis", root)[0] == first
    language = client.get("/api/intake/quick-start").json()["language"]
    assert language["state"] == "ready"
    assert language["override"] == {"default": "writer-c", "model": "writer-a"}
    edited = load_models_config(root)
    edited["models"][first]["base_url"] = "http://changed.invalid"
    save_models_config(edited)
    assert client.get("/api/intake/quick-start").json()["language"]["state"] == "needs_test"
    assert client.put(synthesizer, json={"synthesis": ""}).is_success
    assert client.get("/api/intake/quick-start").json()["language"]["state"] == "ready"
    assert active_connection("synthesis", root)[0] == third


def test_discovered_processor_uses_its_declared_roles(client, temp_osii_root, monkeypatch):
    root = temp_osii_root
    name = "fixture.reader"
    roles = {"chat": "optional"}
    descriptor = {"name": name, "kind": "extractor", "model_requirements": roles}
    monkeypatch.setattr("osii.processors.remote.discover_remote_processors", lambda: [descriptor])
    model = {"type": "ollama-local", "base_url": "http://example.invalid", "capabilities": ["chat"]}
    save_models_config({"version": 1, "defaults": {"chat": "a"}, "models": {
        "a": {**model, "model": "writer-a"}, "b": {**model, "model": "writer-b"},
    }})
    url = f"/api/admin/processors/{name}/models"
    assert client.put(url, json={"chat": "b"}).is_success
    assert resolve_tool_models(name, roles, root) == {"chat": "b"}
    readiness = {"extractors": [{"id": name, "descriptor": descriptor}, {"id": "local.text"}]}
    assignments = processor_models(root, readiness)["assignments"]
    assert assignments[name]["chat"]["active"] == "b"
    assert "local.text" not in assignments
    assert client.put(url, json={"chat": ""}).is_success
    assert resolve_tool_models(name, roles, root) == {"chat": "a"}


def test_adapter_choices_change_indexing_and_reject_incompatible_overrides(client, temp_osii_root):
    root = temp_osii_root
    model = {"type": "openai-compatible", "base_url": "https://example.invalid/v1",
             "model": "vectors", "capabilities": ["embedding"], "api_key_env": "FIXTURE_TOKEN"}
    config = {"version": 1, "defaults": {"embedding": "original"}, "models": {
        "original": model, "custom": {**model, "model": "custom-vectors", "base_url": "https://other.invalid/v1"},
        "local": {**model, "type": "ollama-local"}, "offline": {**model, "enabled": False},
    }}
    save_models_config(config)
    url = "/api/admin/processors/openai.embedder/models"
    readiness = {"embedders": [{"id": "openai.embedder"}]}
    for alias in ("local", "offline", "unknown"):
        assert client.put(url, json={"embedding": alias}).status_code == 422
    original = embedding_binding(root)
    assert client.put(url, json={"embedding": "custom"}).is_success
    assert load_models_config(root)["defaults"]["embedding"] == "original"
    binding = embedding_binding(root)
    assert binding["model"] == "custom-vectors"
    assert binding["connection"]["base_url"] == "https://other.invalid/v1"
    public = processor_models(root, readiness)
    assert "FIXTURE_TOKEN" not in str(public)
    assert public["assignments"]["openai.embedder"]["embedding"]["active"] == "custom"

    del config["models"]["custom"]
    save_models_config(config)
    with pytest.raises(ValueError, match="unavailable"):
        active_connection("embedding", root)
    choice = processor_models(root, readiness)["assignments"]["openai.embedder"]["embedding"]
    assert choice["selected"] == "custom" and not choice["active"]
    assert client.put(url, json={"embedding": ""}).is_success
    assert embedding_binding(root) == original
