from fastapi.testclient import TestClient
import pytest
import requests

from osii_model_provider_bridge.main import CLIENTS, app
from osii.configuration import save_models_config, save_tools_config
from osii.model_gateway_tokens import issue_model_gateway_token
from .fake_openai_server import app as fake_openai_app


def test_processor_override_uses_its_own_endpoint_model_and_key(monkeypatch, tmp_path):
    from osii_model_provider_bridge.main import _model

    monkeypatch.setenv("OSII_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("OSII_ENV_FILE", str(tmp_path / "config" / "secrets.env"))
    monkeypatch.setenv("TEST_CUSTOM_KEY", "custom-key")
    shared = {"type": "openai-compatible", "base_url": "https://default.test/v1",
              "model": "shared", "capabilities": ["chat", "synthesis"]}
    custom = {**shared, "model": "custom", "base_url": "https://custom.test/v1", "api_key_env": "TEST_CUSTOM_KEY"}
    save_models_config({"version": 1, "defaults": {"chat": "a", "synthesis": "a"},
                        "models": {"a": shared, "b": custom}})
    save_tools_config({"version": 1, "processor_models": {"openai.synthesizer": {"synthesis": "b"}}})
    client = CLIENTS["openai"]
    assert _model("openai", "synthesis") == "custom"
    assert client.configured_base_url("synthesis") == custom["base_url"]
    assert client.headers(capability="synthesis")["Authorization"] == "Bearer custom-key"
    assert _model("openai", "chat") == "shared"
    assert client.configured_base_url("chat") == shared["base_url"]
    save_tools_config({"version": 1, "processor_models": {}})
    assert _model("openai", "synthesis") == "shared"


def test_named_connection_does_not_inherit_another_providers_key(monkeypatch, tmp_path):
    monkeypatch.setattr("osii_model_provider_bridge.main._configured_provider", lambda *a: {
        "base_url": "https://embedding.test/v1", "credential_env": "OSII_EMBEDDING_API_KEY"})
    monkeypatch.setenv("OSII_ENV_FILE", str(tmp_path / "empty.env"))
    monkeypatch.setenv("OPENAI_API_KEY", "shared-must-not-leak")
    monkeypatch.setenv("OSII_MODEL_API_KEY", "other-must-not-leak")
    monkeypatch.delenv("OSII_EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("OSII_EMBEDDING_API_KEY_FILE", raising=False)
    assert "Authorization" not in CLIENTS["openai"].headers(capability="embedding")
    monkeypatch.setenv("OSII_EMBEDDING_API_KEY", "embedding-key")
    assert CLIENTS["openai"].headers(capability="embedding")["Authorization"] == "Bearer embedding-key"


@pytest.fixture(autouse=True)
def isolated_model_configuration(monkeypatch, tmp_path):
    """Contract tests must not read the developer's saved model connections."""
    monkeypatch.setenv("OSII_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("OSII_ENV_FILE", str(tmp_path / "config" / "secrets.env"))


def test_provider_client_preserves_ollama_context_error(monkeypatch):
    response = requests.Response()
    response.status_code = 400
    response._content = b'{"error":"the input length exceeds the context length"}'

    monkeypatch.setattr(requests, "request", lambda *args, **kwargs: response)
    with pytest.raises(ValueError, match="exceeds the context length"):
        CLIENTS["ollama"].request("POST", "/api/embed", payload={"input": ["long"]})


@pytest.mark.parametrize("route", ["synthesis", "gateway", "structured_gateway"])
@pytest.mark.parametrize(("required", "runner_limit", "expected_contexts"), [
    (3048, 8192, [4096]),
    (6505, 8192, [4096, 8192]),
    (7900, 12288, [4096, 12288]),
    (6505, 4096, [4096, 8192]),
    (70000, 8192, [4096]),
])
def test_ollama_document_context_keeps_all_evidence_or_reports_overflow(
    monkeypatch, route, required, runner_limit, expected_contexts
):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama.test")
    monkeypatch.setenv("OSII_MODEL_GATEWAY_SECRET", "test-gateway-secret")
    monkeypatch.setattr("osii_model_provider_bridge.main.model_connection", lambda alias: {
        "type": "ollama-local", "base_url": "http://ollama.test",
        "model": "actual", "capabilities": ["chat"],
    })
    evidence = ["Alder 317", "Birch 463", "Cedar 589"]
    document = ("\n" + "instrument log\n" * 1300).join(evidence)
    calls = []

    def ollama(method, url, *, json, **kwargs):
        assert (method, url) == ("POST", "http://ollama.test/api/chat")
        calls.append(json)
        requested = json["options"].get("num_ctx", 4096)
        available = min(requested, runner_limit)
        prompt = json["messages"][-1]["content"]
        response = requests.Response()
        response.status_code = 200
        if required > available:
            if json.get("truncate") is False:
                response.status_code = 400
                response._content = (
                    f'request ({required} tokens) exceeds the available context size '
                    f'({available} tokens), try increasing it'
                ).encode()
                return response
            # Match the old behavior: it answered from the tail and still
            # returned a successful HTTP response.
            prompt = prompt[-len(evidence[-1]):]
        response.json = lambda: {
            "message": {"content": "# Calibration results\n\n" + "\n".join(
                fact for fact in evidence if fact in prompt
            )},
        }
        return response

    monkeypatch.setattr(requests, "request", ollama)
    with TestClient(app) as client:
        if route == "synthesis":
            response = client.post("/ollama/synthesizer/v1/synthesize", json={
                "request_id": "summary", "config": {
                    "model": "actual", "extract_metadata": False, "max_tokens": 512,
                },
                "scope": {"scope_type": "object", "scope_id": "a", "documents": [
                    {"file_id": "a", "filename": "a.txt", "text": document},
                ]},
            })
        else:
            token = issue_model_gateway_token(
                tool_id="toolbox.readable-wiki", job_id="wiki", bindings={"chat": "writer"},
            )
            body = {"model": "writer", "max_tokens": 512, "messages": [
                {"role": "user", "content": document},
            ]}
            if route == "structured_gateway":
                body["response_format"] = {"type": "json_object"}
            response = client.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {token}"},
                json=body,
            )

    if required <= runner_limit:
        assert response.status_code == 200, response.text
        body = response.json()
        markdown = body["markdown"] if route == "synthesis" else body["choices"][0]["message"]["content"]
        assert all(fact in markdown for fact in evidence)
    else:
        assert response.status_code == 422, response.text
        assert f"{required:,} input tokens" in response.text
        assert "smaller synthesis window or wiki input batch" in response.text
    assert [call["options"].get("num_ctx", 4096) for call in calls] == expected_contexts
    assert "num_ctx" not in calls[0]["options"]
    assert all(call["truncate"] is False and call["shift"] is False for call in calls)
    assert all(call["messages"] == calls[0]["messages"] for call in calls)
    assert all(call["options"]["num_predict"] == 512 for call in calls)
    if route == "structured_gateway":
        assert all(call["format"] == "json" for call in calls)


def test_synthesis_explains_output_budget_exhaustion(monkeypatch):
    monkeypatch.setenv("OSII_CHAT_MODEL", "reasoning-model")
    monkeypatch.setattr(CLIENTS["openai"], "request", lambda *args, **kwargs: {
        "choices": [{"message": {"content": None}, "finish_reason": "length"}],
    })
    response = TestClient(app).post("/openai/synthesizer/v1/synthesize", json={
        "request_id": "token-limit",
        "config": {"model": "reasoning-model", "extract_metadata": False},
        "scope": {"scope_type": "object", "scope_id": "a", "documents": [
            {"file_id": "a", "filename": "a.txt", "text": "Input for the summary."},
        ]},
    })
    assert response.status_code == 422
    assert "output token limit" in response.json()["detail"]


def test_ollama_embedding_and_synthesis_contract(monkeypatch):
    monkeypatch.setenv("OLLAMA_EMBEDDING_MODEL", "nomic-embed-text")
    monkeypatch.setenv("OLLAMA_SYNTHESIS_MODEL", "gemma3:4b")

    def fake_request(method, path, **kwargs):
        if path == "/api/embed":
            return {"model": "nomic-embed-text", "embeddings": [[0.0, 1.0]]}
        if path == "/api/chat":
            return {"message": {"content": "# Grounded preview"}}
        if path == "/api/tags":
            return {"models": [{"name": "nomic-embed-text"}]}
        raise AssertionError(path)

    monkeypatch.setattr(CLIENTS["ollama"], "request", fake_request)
    client = TestClient(app)
    descriptor = client.get("/ollama/embedder/v1/descriptor").json()
    assert descriptor["name"] == "ollama.embedder"
    embedded = client.post("/ollama/embedder/v1/embed", json={"request_id": "r1", "inputs": [{"id": "a", "text": "hello"}]})
    assert embedded.status_code == 200
    assert embedded.json()["vectors"] == [{"id": "a", "vector": [0.0, 1.0], "dimensions": 2}]
    synthesized = client.post("/ollama/synthesizer/v1/synthesize", json={"config":{"extract_metadata":False},"request_id": "r2", "scope": {"scope_type": "object", "scope_id": "a", "documents": [{"file_id": "a", "filename": "a.txt", "text": "hello"}]}})
    assert synthesized.status_code == 200
    assert synthesized.json()["metadata"]["provider"] == "ollama"


def test_synthesis_passes_wiki_guidance_and_output_limit_to_ollama(monkeypatch, tmp_path):
    monkeypatch.setenv("OSII_ROOT", str(tmp_path))
    seen = {}

    def fake_request(method, path, **kwargs):
        assert path == "/api/chat"
        seen.update(kwargs["payload"])
        return {"message": {"content": "# Demonstration Wiki\n\nGrounded fact [Source 1]."}}

    monkeypatch.setattr(CLIENTS["ollama"], "request", fake_request)
    response = TestClient(app).post(
        "/ollama/synthesizer/v1/synthesize",
        json={
            "request_id": "wiki-1",
            "scope": {
                "scope_type": "object",
                "scope_id": "doc-1",
                "documents": [{"file_id": "doc-1", "filename": "report.txt", "text": "Grounded fact."}],
            },
            "expert_context": "Focus on experimental results.",
            "config": {
                "instructions": "Create a grounded wiki.",
                "max_tokens": 1800,
                "extract_metadata": False,
            },
        },
    )

    assert response.status_code == 200
    assert "Create a grounded wiki." in seen["messages"][0]["content"]
    assert "Focus on experimental results." in seen["messages"][0]["content"]
    assert "[Source 1] (report.txt)" in seen["messages"][0]["content"]
    assert seen["options"]["num_predict"] == 1800


def test_ollama_embedding_has_small_us_model_default(monkeypatch, tmp_path):
    monkeypatch.setenv("OSII_ROOT", str(tmp_path))
    monkeypatch.delenv("OLLAMA_EMBEDDING_MODEL", raising=False)
    seen = {}

    def fake_request(method, path, **kwargs):
        seen.update(kwargs["payload"])
        return {"model": "all-minilm", "embeddings": [[1.0, 0.0]]}

    monkeypatch.setattr(CLIENTS["ollama"], "request", fake_request)
    monkeypatch.setattr("osii_model_provider_bridge.main._ollama_model_digest", lambda _: None)
    response = TestClient(app).post("/ollama/embedder/v1/embed", json={"request_id": "r", "inputs": [{"id": "a", "text": "hello"}]})
    assert response.status_code == 200
    assert seen["model"] == "all-minilm"


def test_openai_chat_and_synthesis_use_openai_compatible_route(monkeypatch, tmp_path):
    monkeypatch.setenv("OSII_ROOT", str(tmp_path))
    monkeypatch.setenv("OPENAI_CHAT_MODEL", "openai-chat-v1")
    monkeypatch.setenv("OPENAI_SYNTHESIS_MODEL", "openai-chat-v1")
    calls = []

    def fake_request(method, path, **kwargs):
        calls.append((method, path, kwargs["payload"]))
        if path == "/embeddings":
            return {
                "model": kwargs["payload"]["model"],
                "data": [{"index": 0, "embedding": [0.25, 0.75]}],
            }
        return {
            "model": kwargs["payload"]["model"],
            "choices": [
                {"message": {"content": "# OpenAI-compatible-grounded output"}, "finish_reason": "stop"}
            ],
        }

    monkeypatch.setattr(CLIENTS["openai"], "request", fake_request)
    client = TestClient(app)
    descriptor = client.get("/openai/synthesizer/v1/descriptor").json()
    synthesis = client.post(
        "/openai/synthesizer/v1/synthesize",
        json={
            "request_id": "s1",
            "config": {"extract_metadata": False},
            "scope": {
                "scope_type": "object",
                "scope_id": "doc-1",
                "documents": [
                    {"file_id": "doc-1", "filename": "report.txt", "text": "Grounded fact."}
                ],
            },
        },
    )
    chat = client.post(
        "/openai/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "Hello"}]},
    )
    embedded = client.post(
        "/openai/embedder/v1/embed",
        json={
            "request_id": "e1",
            "inputs": [{"id": "doc-1", "text": "Grounded fact."}],
            "config": {"model": "openai-embed-v1"},
        },
    )

    assert descriptor["name"] == "openai.synthesizer"
    assert synthesis.status_code == 200
    assert synthesis.json()["metadata"]["provider"] == "openai"
    assert chat.status_code == 200
    assert embedded.status_code == 200
    assert embedded.json()["vectors"][0]["dimensions"] == 2
    assert embedded.json()["metadata"]["endpoint_type"] == "openai-compatible"
    assert chat.json()["provider"] == "openai"
    assert [path for _, path, _ in calls].count("/chat/completions") == 2
    assert [path for _, path, _ in calls].count("/embeddings") == 1


def test_openai_http_uses_standard_environment_variables(monkeypatch, tmp_path):
    monkeypatch.setenv("OSII_ROOT", str(tmp_path))
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_BASE_URL", "https://openai.example.test/api/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "alias-key")
    seen = {}

    class Response:
        text = ""
        status_code = 200

        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def json():
            return {"data": []}

    def fake_request(method, url, **kwargs):
        assert method == "GET"
        seen["url"] = url
        seen.update(kwargs)
        return Response()

    monkeypatch.setattr(requests, "request", fake_request)
    payload = CLIENTS["openai"].request("GET", "/models")

    assert payload == {"data": []}
    assert seen["url"] == "https://openai.example.test/api/v1/models"
    assert seen["headers"]["Authorization"] == "Bearer alias-key"


def test_openai_http_reads_api_key_from_container_secret(monkeypatch, tmp_path):
    monkeypatch.setenv("OSII_ROOT", str(tmp_path))
    monkeypatch.setenv("OPENAI_BASE_URL", "https://openai.example.test/api/v1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    secret = tmp_path / "openai_api_key"
    secret.write_text("secret-file-key\n", encoding="utf-8")
    monkeypatch.setenv("OPENAI_API_KEY_FILE", str(secret))
    seen = {}

    class Response:
        text = ""
        status_code = 200

        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def json():
            return {"data": []}

    def fake_request(method, url, **kwargs):
        seen.update(kwargs)
        return Response()

    monkeypatch.setattr(requests, "request", fake_request)
    CLIENTS["openai"].request("GET", "/models")

    assert seen["headers"]["Authorization"] == "Bearer secret-file-key"


def test_openai_embedding_retries_without_optional_encoding_format(monkeypatch, tmp_path):
    monkeypatch.setenv("OSII_ROOT", str(tmp_path))
    calls = []

    def fake_request(method, path, **kwargs):
        calls.append(kwargs["payload"])
        if "encoding_format" in kwargs["payload"]:
            raise ValueError("optional field is not supported")
        return {"model": "embed-v1", "data": [{"embedding": [1.0, 0.0]}]}

    monkeypatch.setattr(CLIENTS["openai"], "request", fake_request)
    response = TestClient(app).post(
        "/openai/embedder/v1/embed",
        json={
            "request_id": "retry",
            "inputs": [{"id": "doc", "text": "hello"}],
            "config": {"model": "embed-v1"},
        },
    )

    assert response.status_code == 200
    assert len(calls) == 2
    assert "encoding_format" not in calls[1]


def test_fake_openai_server_enforces_contract():
    client = TestClient(fake_openai_app)
    assert client.get("/api/v1/models").status_code == 401
    headers = {"Authorization": "Bearer local-emulator-key"}
    models = client.get("/api/v1/models", headers=headers)
    chat = client.post(
        "/api/v1/chat/completions",
        headers=headers,
        json={
            "model": "fixture-chat-model",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    embeddings = client.post(
        "/api/v1/embeddings",
        headers=headers,
        json={"model": "fixture-embedding-model", "input": ["hello"]},
    )
    assert embeddings.status_code == 200
    assert len(embeddings.json()["data"][0]["embedding"]) == 3

    assert models.status_code == 200
    assert chat.json()["choices"][0]["message"]["content"]


def test_model_gateway_forwards_alias_to_configured_openai_model(monkeypatch, tmp_path):
    monkeypatch.setenv("OSII_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("OSII_MODEL_GATEWAY_SECRET", "test-gateway-secret")
    monkeypatch.setenv("OPENAI_API_KEY", "provider-secret")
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
    seen = {}

    class Response:
        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def json():
            return {
                "id": "chatcmpl-upstream",
                "object": "chat.completion",
                "model": "vendor/high-quality-instruct",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "Grounded."}, "finish_reason": "stop"}],
            }

    def fake_request(method, url, **kwargs):
        seen.update({"method": method, "url": url, **kwargs})
        return Response()

    monkeypatch.setattr(requests, "request", fake_request)
    token = issue_model_gateway_token(
        tool_id="readable-llm-wiki",
        job_id="job-1",
        bindings={"chat": "top"},
        max_requests=3,
    )
    response = TestClient(app).post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json={"model": "top", "messages": [{"role": "user", "content": "hello"}]},
    )

    assert response.status_code == 200
    assert seen["url"] == "https://models.example.test/v1/chat/completions"
    assert seen["json"]["model"] == "vendor/high-quality-instruct"
    assert seen["headers"]["Authorization"] == "Bearer provider-secret"
    assert response.json()["osii"] == {"connection": "top", "provider_type": "openai-compatible"}


def test_model_gateway_token_cannot_select_another_connection(monkeypatch, tmp_path):
    monkeypatch.setenv("OSII_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("OSII_MODEL_GATEWAY_SECRET", "test-gateway-secret")
    save_models_config({
        "version": 1,
        "models": {
            "mid": {"type": "ollama-local", "base_url": "http://127.0.0.1:11434", "model": "model-mid", "capabilities": ["chat"]},
            "top": {"type": "ollama-local", "base_url": "http://127.0.0.1:11434", "model": "model-top", "capabilities": ["chat"]},
        },
        "defaults": {"chat": "mid"},
    })
    token = issue_model_gateway_token(tool_id="concept-wiki", job_id="job-2", bindings={"chat": "mid"})

    response = TestClient(app).post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json={"model": "top", "messages": [{"role": "user", "content": "hello"}]},
    )

    assert response.status_code == 403


@pytest.mark.parametrize("provider", ["ollama-local", "openai-compatible"])
@pytest.mark.parametrize("mode", ["json_schema", "json_object"])
def test_gateway_routes_structured_chat_and_preserves_the_stop_reason(monkeypatch, provider, mode):
    monkeypatch.setenv("OSII_MODEL_GATEWAY_SECRET", "test-gateway-secret")
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    monkeypatch.setattr("osii_model_provider_bridge.main.model_connection", lambda alias: {
        "type": provider, "base_url": "http://provider.test", "model": "actual", "capabilities": ["chat"],
    })
    schema = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"], "additionalProperties": False}
    response_format = {"type": mode}
    if mode == "json_schema":
        response_format["json_schema"] = {"name": "example", "schema": schema, "strict": True}
    calls = []

    def reply(method, url, *, json, **kwargs):
        calls.append((url, json))
        response = requests.Response()
        response.status_code = 200
        if provider == "ollama-local":
            response.json = lambda: {"model": "reported", "message": {"content": ""}, "done_reason": "length", "prompt_eval_count": 13, "eval_count": 7}
        else:
            response.json = lambda: {"model": "reported", "choices": [{"finish_reason": "length"}], "usage": {"prompt_tokens": 13, "completion_tokens": 7, "total_tokens": 20}}
        return response

    monkeypatch.setattr(requests, "request", reply)
    token = issue_model_gateway_token(tool_id="test", job_id="structured", bindings={"chat": "writer"})
    result = TestClient(app).post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json={"model": "writer", "messages": [{"role": "user", "content": "Return JSON."}], "response_format": response_format},
    )
    assert result.status_code == 200, result.text
    url, body = calls[0]
    assert body["model"] == "actual"
    if provider == "ollama-local":
        assert url.endswith("/api/chat")
        assert body["format"] == (schema if mode == "json_schema" else "json")
    else:
        assert url.endswith("/chat/completions")
        assert body["response_format"] == response_format
    assert result.json()["choices"][0]["finish_reason"] == "length"
    assert result.json()["model"] == "reported"
    assert result.json()["usage"]["completion_tokens"] == 7


def test_gateway_reports_provider_rejection_without_a_second_request(monkeypatch):
    monkeypatch.setenv("OSII_MODEL_GATEWAY_SECRET", "test-gateway-secret")
    monkeypatch.setattr("osii_model_provider_bridge.main.model_connection", lambda alias: {
        "type": "openai-compatible", "base_url": "http://provider.test", "model": "actual", "capabilities": ["chat"],
    })
    calls = []

    def reject(method, url, **kwargs):
        calls.append(kwargs["json"])
        response = requests.Response()
        response.status_code = 400
        response._content = b"private response content"
        return response

    monkeypatch.setattr(requests, "request", reject)
    token = issue_model_gateway_token(tool_id="test", job_id="rejected", bindings={"chat": "writer"})
    result = TestClient(app).post(
        "/v1/chat/completions", headers={"Authorization": f"Bearer {token}"},
        json={"model": "writer", "messages": [{"role": "user", "content": "Return JSON."}], "response_format": {"type": "json_object"}},
    )
    assert result.status_code == 422, result.text
    assert result.json()["detail"]["model"] == "actual"
    assert result.json()["detail"]["provider_status"] == 400
    assert "private response content" not in result.text and len(calls) == 1


def test_model_gateway_token_stops_working_when_job_revokes_it(monkeypatch):
    monkeypatch.setenv("OSII_MODEL_GATEWAY_SECRET", "test-gateway-secret")
    token = issue_model_gateway_token(
        tool_id="readable-llm-wiki",
        job_id="completed-job",
        bindings={"chat": "top"},
    )
    headers = {"Authorization": f"Bearer {token}"}
    client = TestClient(app)

    assert client.get("/v1/models", headers=headers).status_code == 200
    assert client.post("/v1/tokens/revoke", headers=headers).status_code == 200
    rejected = client.get("/v1/models", headers=headers)

    assert rejected.status_code == 401
    assert "no longer active" in rejected.json()["detail"]


def test_long_synthesis_windows_cover_all_text_and_resume_successful_calls():
    from osii.processor_sdk import SynthesisRequest
    from osii.processors.text import chat_synthesizer_descriptor
    from osii.processors.synthesis import synthesize_bounded, synthesis_call_estimate
    text = 'START_MARKER ' + 'x' * 205550 + ' END_MARKER'
    request = SynthesisRequest(request_id='bounded', config={'extract_metadata':False}, scope={'scope_type':'object', 'scope_id':'doc',
        'documents':[{'file_id':'doc','filename':'OPAQUE.pdf','text':text}]})
    saved={}; calls=[]; failed=[False]
    def checkpoint(key, value=None):
        if value is not None: saved[key]=value
        return saved.get(key)
    def complete(messages):
        calls.append(messages[0]['content'])
        if len(calls)==2 and not failed[0]:
            failed[0]=True
            raise ValueError('synthetic transient provider failure')
        return '# Gardening and Landscape Design\n\nGrounded summary [doc].', {}
    with pytest.raises(ValueError, match='synthetic transient'):
        synthesize_bounded(request,chat_synthesizer_descriptor(),'test-model',complete,checkpoint=checkpoint)
    result=synthesize_bounded(request,chat_synthesizer_descriptor(),'test-model',complete,checkpoint=checkpoint)
    assert result.metadata['input_windows']==3
    assert result.metadata['model_calls']==synthesis_call_estimate(len(text),extract_metadata=False)==4
    assert result.metadata['document_title']=='Gardening and Landscape Design'
    assert result.metadata['title_method']=='model_generated'
    assert sum('START_MARKER' in prompt for prompt in calls)==1
    assert any('END_MARKER' in prompt for prompt in calls)
    assert len(calls)==5  # one failed request; first successful window was reused
    assert all(len(prompt)<101000 for prompt in calls)
    request.config={'max_input_windows':1}
    with pytest.raises(ValueError,match='window budget'):
        synthesize_bounded(request,chat_synthesizer_descriptor(),'test-model',lambda _: pytest.fail('Budget checked before model call'))


def test_synthesis_titles_are_optional_metadata_and_multi_source_has_no_document_title():
    from osii.processor_sdk import SynthesisRequest
    from osii.processors.text import chat_synthesizer_descriptor, model_synthesis_response, LocalExtractivePreviewSynthesizer
    request=SynthesisRequest(request_id='titles',scope={'scope_type':'object', 'scope_id':'doc',
        'documents':[{'file_id':'doc','filename':'OPAQUE.pdf','text':'Practical Gardening Handbook\nDetailed source text.'}]})
    response=model_synthesis_response(request,chat_synthesizer_descriptor(),'# Summary\nGrounded output','test')
    assert response.metadata['document_title']=='Practical Gardening Handbook'
    assert response.metadata['title_method']=='source_first_line'
    assert LocalExtractivePreviewSynthesizer().synthesize(request).metadata['title_method']=='source_first_line'
    request.scope.documents.append(request.scope.documents[0])
    assert 'document_title' not in model_synthesis_response(request,chat_synthesizer_descriptor(),'# Combined Sources','test').metadata


def test_gateway_rejects_connection_changed_during_job(monkeypatch):
    import hashlib
    import json
    from fastapi import HTTPException
    from osii_model_provider_bridge.main import _bound_connection
    connection = {"model": "first", "capabilities": ["chat"]}
    fingerprint = hashlib.sha256(json.dumps(connection, sort_keys=True).encode()).hexdigest()
    monkeypatch.setattr("osii_model_provider_bridge.main.model_connection", lambda alias: connection)
    claims = {"bindings": {"chat": "chosen"}, "connection_fingerprints": {"chat": fingerprint}}
    assert _bound_connection(claims, "chat", "chosen")[1]["model"] == "first"
    connection["model"] = "second"
    with pytest.raises(HTTPException) as error:
        _bound_connection(claims, "chat", "chosen")
    assert error.value.status_code == 409


def test_independent_metadata_tool_uses_selected_gateway_and_returns_suggestions(monkeypatch):
    import json
    calls = []
    class Response:
        def raise_for_status(self): pass
        def json(self):
            return {"choices": [{"message": {"content": json.dumps({"title": {"value": "Calibration", "evidence": "Thermal calibration"}, "author": {"value": None}, "date": {"value": None}})}}]}
    def post(url, **kwargs):
        calls.append((url, kwargs))
        return Response()
    monkeypatch.setattr("osii_model_provider_bridge.main.requests.post", post)
    monkeypatch.setattr("osii_model_provider_bridge.main.model_connection", lambda alias: {"type": "ollama-local"})
    response = TestClient(app).post("/metadata/v1/enrich", json={"request_id": "metadata", "scope": {"scope_type": "object", "scope_id": "document", "documents": [{"file_id": "document", "filename": "opaque.pdf", "text": "Thermal calibration improved."}]}, "model_context": {"gateway_url": "http://gateway.test/v1", "token": "job-grant", "bindings": {"chat": "chosen"}}})
    assert response.status_code == 200, response.text
    artifact = response.json()["artifacts"][0]
    assert artifact["kind"] == "document_metadata"
    assert artifact["metadata"]["suggestions_only"] is True
    assert artifact["metadata"]["document_metadata"]["author"]["value"] is None
    assert next(row for row in artifact["standard_data"]["rows"] if row["field"] == "title")["evidence"] == "Thermal calibration"
    assert calls[0][0] == "http://gateway.test/v1/chat/completions"
    assert calls[0][1]["json"]["model"] == "chosen"
    structured = calls[0][1]["json"]["response_format"]
    assert structured["type"] == "json_schema"
    assert "title" in structured["json_schema"]["schema"]["required"]


def test_local_saved_key_rotation_reaches_generation_headers(monkeypatch, tmp_path):
    secrets = tmp_path / "secrets.env"
    monkeypatch.setenv("OSII_ENV_FILE", str(secrets))
    monkeypatch.setenv("OSII_ALLOW_LOCAL_CONFIG_WRITES", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "bad-startup-key")
    monkeypatch.delenv("OPENAI_API_KEY_FILE", raising=False)
    monkeypatch.setattr("osii_model_provider_bridge.main._configured_provider", lambda *a: {
        "base_url": "https://litellm.test/v1", "credential_env": "OPENAI_API_KEY"})
    for key in ("new-key", "rotated-key"):
        secrets.write_text(f'OPENAI_API_KEY="{key}"\n')
        assert CLIENTS["openai"].headers(capability="chat")["Authorization"] == f"Bearer {key}"
    monkeypatch.setenv("OSII_ALLOW_LOCAL_CONFIG_WRITES", "false")
    assert CLIENTS["openai"].headers(capability="chat")["Authorization"] == "Bearer bad-startup-key"


def test_local_replacement_overrides_optional_missing_key_file(monkeypatch, tmp_path):
    from osii_model_provider_bridge.env_credentials import resolve_secret
    monkeypatch.setenv("OPENAI_API_KEY_FILE", str(tmp_path / "provider-key"))
    monkeypatch.setenv("OSII_ALLOW_LOCAL_CONFIG_WRITES", "true")
    secrets = tmp_path / "secrets.env"
    monkeypatch.setenv("OSII_ENV_FILE", str(secrets))
    secrets.write_text('OPENAI_API_KEY="local-replacement"\n')
    assert resolve_secret("OPENAI_API_KEY") == "local-replacement"


def test_bridge_credential_file_must_contain_one_valid_key(monkeypatch, tmp_path):
    from osii_model_provider_bridge.env_credentials import resolve_secret

    secret = tmp_path / "provider-key"
    monkeypatch.setenv("OPENAI_API_KEY_FILE", str(secret))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OSII_ENV_FILE", raising=False)
    secret.write_bytes(b"\xffinvalid-key")
    assert resolve_secret("OPENAI_API_KEY") == ""
    secret.write_text("valid-key\n", encoding="utf-8")
    assert resolve_secret("OPENAI_API_KEY") == "valid-key"


@pytest.mark.parametrize("route", ["synthesis", "gateway"])
def test_ollama_discards_suspected_clipped_success(monkeypatch, route):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama.test")
    monkeypatch.setattr("osii_model_provider_bridge.main.model_connection", lambda alias: {
        "type": "ollama-local", "model": "actual", "capabilities": ["chat"],
    })
    calls = []

    def reply(method, url, *, json, **kwargs):
        calls.append(json)
        response = requests.Response()
        response.status_code = 200
        response.json = lambda: {
            "message": {"content": "Tail only"}, "prompt_eval_count": 2048, "eval_count": 2,
        }
        return response

    monkeypatch.setattr(requests, "request", reply)
    document = "instrument log " * 3500
    if route == "gateway":
        token = issue_model_gateway_token(tool_id="wiki", job_id="clipped", bindings={"chat": "writer"})
        result = TestClient(app).post("/v1/chat/completions",
            headers={"Authorization": f"Bearer {token}"},
            json={"model": "writer", "messages": [{"role": "user", "content": document}]})
    else:
        result = TestClient(app).post("/ollama/synthesizer/v1/synthesize", json={
            "request_id": "clipped",
            "config": {"model": "actual", "extract_metadata": False},
            "scope": {"scope_type": "object", "scope_id": "source", "documents": [
                {"file_id": "source", "filename": "report.pdf", "text": document},
            ]},
        })
    assert result.status_code == 422
    assert "appears to have truncated the input" in result.text
    assert "Tail only" not in result.text
    assert len(calls) == 1


def test_advanced_settings_and_quota_are_shared_between_chat_and_processor_gateway(monkeypatch):
    monkeypatch.setenv("OSII_MODEL_GATEWAY_SECRET", "test-gateway-secret")
    save_models_config({
        "version": 1,
        "models": {"writer": {
            "type": "openai-compatible", "base_url": "https://models.example.test/v1",
            "model": "fixture-chat", "capabilities": ["chat", "synthesis"],
            "advanced": {
                "limits": {"requests_per_minute": 1, "wait_seconds": 0},
                "chat": {"reasoning_effort": "low", "token_parameter": "max_completion_tokens"},
            },
        }},
        "defaults": {"chat": "writer", "synthesis": "writer"},
    })
    calls = []

    def send(method, url, **kwargs):
        calls.append(kwargs)
        response = requests.Response()
        response.status_code = 200
        response.json = lambda: {"choices": [{"message": {"content": "OK"}}]}
        return response

    monkeypatch.setattr(requests, "request", send)
    token = issue_model_gateway_token(tool_id="wiki", job_id="controlled", bindings={"chat": "writer"})
    client = TestClient(app)
    messages = [{"role": "user", "content": "Reply OK"}]
    chat = client.post("/openai/v1/chat/completions", json={"messages": messages, "max_tokens": 100})
    assert chat.status_code == 200, chat.text
    assert calls[0]["json"] == {
        "model": "fixture-chat", "messages": messages, "max_completion_tokens": 100,
        "reasoning_effort": "low",
    }
    gateway = client.post("/v1/chat/completions", headers={"Authorization": f"Bearer {token}"},
                          json={"model": "writer", "messages": messages})
    assert gateway.status_code == 429, gateway.text
    assert "per-minute rate limit" in gateway.json()["detail"]
    assert gateway.headers["x-should-retry"] == "false"
    assert len(calls) == 1


def test_gateway_destination_binding_rejects_changed_ollama_host(monkeypatch):
    from fastapi import HTTPException
    from osii_model_provider_bridge.main import _bound_connection
    from osii.model_gateway_tokens import connection_fingerprint
    conn = {"type": "ollama-local", "base_url": "http://localhost:11434", "capabilities": ["chat"]}
    monkeypatch.setattr("osii_model_provider_bridge.main.model_connection", lambda alias: conn)
    claims = {"bindings": {"chat": "chosen"}, "bind_destination": True,
              "connection_fingerprints": {"chat": connection_fingerprint(conn)}}
    monkeypatch.setenv("OLLAMA_BASE_URL", "https://models.example.org")
    with pytest.raises(HTTPException) as error:
        _bound_connection(claims, "chat", "chosen")
    assert error.value.status_code == 409
