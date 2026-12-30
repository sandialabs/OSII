from __future__ import annotations

from osii.processors.synthesis import synthesize_bounded
from osii.processors.file_insights import FileSummary, FileTopics
from osii.processors.document_metadata import metadata_prompt, parse_document_metadata

from functools import partial
import json
import os
from pathlib import Path
import threading
import time
from typing import Annotated, Any, Literal
import uuid

import requests
from osii.openai_settings import embedding_settings_digest
from osii.openai_transport import ModelRequestLimit, request_openai
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from osii_model_provider_bridge.env_credentials import resolve_secret
from osii.processors.ollama_context import (
    OllamaPromptIncomplete,
    complete_document_chat,
    raise_for_context_overflow,
)

from osii.processor_sdk import (
    Capability,
    Embedder,
    Enricher,
    EnrichmentRequest,
    EnrichmentResponse,
    Artifact,
    TableArtifactData,
    TableColumn,
    EmbeddingRequest,
    EmbeddingResponse,
    EmbeddingVector,
    ProcessorDescriptor,
    ProcessorKind,
    ProvenanceRef,
    SynthesisRequest,
    SynthesisResponse,
    Synthesizer,
    create_processor_app,
)
from osii.configuration import load_models_config, model_connection
from osii.domain.model_provider_config import adapter_alias
from osii.model_gateway_tokens import connection_fingerprint, gateway_destination, verify_model_gateway_token


class CircuitBreaker:
    def __init__(self, failures: int = 2, cooldown: float = 30.0) -> None:
        self.threshold = failures
        self.cooldown = cooldown
        self.failures = 0
        self.open_until = 0.0
        self.lock = threading.Lock()

    def before(self) -> None:
        with self.lock:
            if self.open_until > time.monotonic():
                raise RuntimeError("Provider circuit is temporarily open after repeated failures.")

    def success(self) -> None:
        with self.lock:
            self.failures = 0
            self.open_until = 0.0

    def failure(self) -> None:
        with self.lock:
            self.failures += 1
            if self.failures >= self.threshold:
                self.open_until = time.monotonic() + self.cooldown


class ProviderHTTP:
    def __init__(self, provider: str) -> None:
        self.provider = provider
        self.breaker = CircuitBreaker()

    def configured_base_url(self, capability: str | None = None) -> str:
        return self._base_url(_configured_provider(self.provider, capability) or {})

    def _base_url(self, configured: dict) -> str:
        if configured.get("base_url"):
            return str(configured["base_url"]).rstrip("/")
        if self.provider == "ollama":
            return os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
        return (
            os.getenv("OPENAI_BASE_URL", "").strip()
            or os.getenv("OSII_MODEL_BASE_URL", "").strip()
        ).rstrip("/")

    def headers(
        self,
        *,
        content_type: str | None = "application/json",
        capability: str | None = None,
    ) -> dict[str, str]:
        connection = _configured_provider(self.provider, capability) or {}
        return self._headers(connection, content_type)

    def _headers(self, configured: dict, content_type: str | None = "application/json") -> dict[str, str]:
        headers = {"Content-Type": content_type} if content_type else {}
        if self.provider == "ollama":
            return headers
        configured_env = str(configured.get("credential_env") or "").strip()
        # A selected connection owns its credentials. Never leak a shared key
        # to another endpoint when its explicitly named key is absent.
        env_names = [configured_env] if configured_env else [
            "OPENAI_API_KEY", os.getenv("OSII_MODEL_API_KEY_ENV", "OSII_MODEL_API_KEY"),
        ]
        key = resolve_secret(*env_names)
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def request(
        self,
        method: str,
        path: str,
        *,
        payload: dict | None = None,
        timeout: float = 60,
        capability: str | None = None,
        retry: bool = True,
    ) -> dict:
        connection = _configured_provider(self.provider, capability) or {}
        base_url = self._base_url(connection)
        if not base_url:
            raise ValueError("Provider base URL is not configured.")
        self.breaker.before()
        try:
            send = partial(requests.request, method)
            headers = self._headers(connection)
            if self.provider == "openai":
                response = request_openai(send, base_url, path, payload=payload, headers=headers,
                                          timeout=(3.0, timeout), advanced=connection.get("advanced"), retry=retry)
            else:
                response = send(f"{base_url}{path}", json=payload, headers=headers, timeout=(3.0, timeout))
            response.raise_for_status()
            data = response.json()
        except ModelRequestLimit:
            raise
        except requests.HTTPError as exc:
            if self.provider == "ollama" and path == "/api/chat" and (payload or {}).get("truncate") is False:
                raise_for_context_overflow(exc.response)
            detail = (exc.response.text or str(exc))[:1000]
            if exc.response.status_code == 429:
                raise ModelRequestLimit(f"{self.provider} rate limit (HTTP 429): {detail}") from exc
            if 400 <= exc.response.status_code < 500:
                # Processor API reports invalid provider inputs as 422 so the
                # caller can adjust them instead of treating them as downtime
                # or opening the availability circuit breaker.
                raise ValueError(
                    f"{self.provider} rejected the request: HTTP "
                    f"{exc.response.status_code} - {detail}"
                ) from exc
            self.breaker.failure()
            raise RuntimeError(f"{self.provider} request failed: {exc} - {detail}") from exc
        except (requests.RequestException, ValueError) as exc:
            self.breaker.failure()
            raise RuntimeError(f"{self.provider} request failed: {exc}") from exc
        self.breaker.success()
        return data

CLIENTS = {name: ProviderHTTP(name) for name in ("ollama", "openai")}
_OLLAMA_MODEL_CACHE: tuple[str, float, list[dict[str, Any]]] = ("", 0.0, [])
from osii.processors.text import synthesis_prompt, chat_synthesizer_descriptor, model_synthesis_response


def _ollama_model_digest(model: str) -> str | None:
    global _OLLAMA_MODEL_CACHE
    endpoint = CLIENTS["ollama"].configured_base_url("embedding")
    cached_url, cached_at, rows = _OLLAMA_MODEL_CACHE
    if endpoint != cached_url or time.monotonic() - cached_at > 60:
        payload = CLIENTS["ollama"].request("GET", "/api/tags", timeout=8, capability="embedding")
        rows = [item for item in payload.get("models", []) if isinstance(item, dict)]
        _OLLAMA_MODEL_CACHE = (endpoint, time.monotonic(), rows)
    record = next((item for item in rows if item.get("model") == model or item.get("name") == model), None)
    return str(record.get("digest")) if record and record.get("digest") else None


def _configured_provider(provider: str, capability: str | None = None) -> dict[str, Any] | None:
    configuration = load_models_config()
    defaults = configuration.get("defaults", {})
    models = configuration.get("models", {})
    expected_type = "ollama-local" if provider == "ollama" else "openai-compatible"
    candidates = (
        ("embedding", "embedding_model"),
        ("synthesis", "synthesis_model"),
        ("chat", "chat_model"),
    )
    if capability:
        candidates = tuple(item for item in candidates if item[0] == capability)
    for candidate_capability, field in candidates:
        alias = str(defaults.get(candidate_capability) or "")
        if candidate_capability in {"synthesis", "embedding"}:
            kind = "synthesizer" if candidate_capability == "synthesis" else "embedder"
            alias = adapter_alias(f"{provider}.{kind}", configuration)
        record = models.get(alias) if isinstance(models, dict) else None
        if isinstance(record, dict) and record.get("enabled", True) and record.get("type") == expected_type:
            return {
                "id": alias,
                "type": provider,
                "base_url": record.get("base_url"),
                "credential_env": record.get("api_key_env"),
                "advanced": record.get("advanced"),
                field: record.get("model"),
                "enabled": True,
            }
    root = Path(os.getenv("OSII_ROOT", "./osii-data/.osii"))
    try:
        records = json.loads((root / "state" / "model_providers.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    candidates = sorted((item for item in records if item.get("type") == provider and item.get("enabled")), key=lambda item: int(item.get("priority", 100)))
    return candidates[0] if candidates else None


def _model(provider: str, capability: str, config: dict[str, Any] | None = None) -> str:
    explicit = str((config or {}).get("model") or "").strip()
    configured = _configured_provider(provider, capability) or {}
    selected = str(configured.get(f"{capability}_model") or "").strip()
    prefix = {"ollama": "OLLAMA", "openai": "OPENAI"}[provider]
    default = ""
    if provider == "ollama":
        default = "all-minilm" if capability == "embedding" else "llama3.2:1b"
    value = explicit or selected or os.getenv(f"{prefix}_{capability.upper()}_MODEL", "").strip() or default
    if not value:
        raise ValueError(f"No {capability} model is selected for {provider}.")
    return value


class ProviderEmbedder(Embedder):
    def __init__(self, provider: str) -> None:
        self.provider = provider
        self.descriptor = ProcessorDescriptor(
            name=f"{provider}.embedder",
            version="1.0.0",
            display_name=f"{provider.title()} Embedder",
            description=f"Processor API adapter for an explicitly selected {provider} embedding model.",
            kind=ProcessorKind.EMBEDDER,
            capabilities=Capability(output_kinds=["embedding_vector"]),
        )

    def embed(self, request: EmbeddingRequest) -> EmbeddingResponse:
        model = _model(self.provider, "embedding", request.config)
        texts = [item.text for item in request.inputs]
        if self.provider == "ollama":
            payload = CLIENTS[self.provider].request("POST", "/api/embed", payload={"model": model, "input": texts, "truncate": False}, capability="embedding")
            rows = payload.get("embeddings")
            model_digest = _ollama_model_digest(model)
        else:
            try:
                payload = CLIENTS[self.provider].request("POST", "/embeddings", payload={"model": model, "input": texts, "encoding_format": "float"}, capability="embedding")
            except ValueError:
                # Some otherwise OpenAI-compatible providers reject the optional
                # encoding_format field. Retry the same vector space request
                # using only the required model and input fields.
                payload = CLIENTS[self.provider].request("POST", "/embeddings", payload={"model": model, "input": texts}, capability="embedding")
            rows = [row.get("embedding") for row in payload.get("data", [])]
            connection = _configured_provider(self.provider, "embedding") or {}
            model_digest = embedding_settings_digest(connection.get("advanced"))
        if not isinstance(rows, list) or len(rows) != len(texts):
            raise ValueError("Provider returned an invalid number of embedding vectors.")
        vectors = []
        for item, row in zip(request.inputs, rows, strict=True):
            if not isinstance(row, list) or not row:
                raise ValueError("Provider returned an empty or invalid embedding vector.")
            vectors.append(EmbeddingVector(id=item.id, vector=[float(value) for value in row], dimensions=len(row)))
        return EmbeddingResponse(
            request_id=request.request_id,
            processor=self.descriptor,
            model=str(payload.get("model") or model),
            vectors=vectors,
            normalized=self.provider == "ollama",
            metadata={"provider": self.provider, "endpoint_type": "ollama-native" if self.provider == "ollama" else "openai-compatible", "semantic": True, **({"model_digest": model_digest} if model_digest else {})},
        )


_scope_prompt = synthesis_prompt

class ProviderSynthesizer(Synthesizer):
    def __init__(self, provider: str) -> None:
        self.provider = provider
        self.descriptor = chat_synthesizer_descriptor(provider)

    def synthesize(self, request: SynthesisRequest) -> SynthesisResponse:
        model = _model(self.provider, "synthesis", request.config)
        max_tokens = max(256, min(int(request.config.get("max_tokens", 1200)), 4000))
        temperature = max(0.0, min(float(request.config.get("temperature", 0.2)), 2.0))
        context_warnings = []

        def complete(messages, *, metadata=False):
            if self.provider == "ollama":
                provider_payload = {"model": model, "messages": messages, "stream": False, "options": {"num_predict": max_tokens, "temperature": temperature}}
                if metadata:
                    provider_payload["format"] = _metadata_schema()
                try:
                    payload = complete_document_chat(
                        lambda body: CLIENTS["ollama"].request(
                            "POST", "/api/chat", payload=body, timeout=180, capability="synthesis"
                        ),
                        provider_payload,
                    )
                except OllamaPromptIncomplete as exc:
                    if metadata:
                        context_warnings.append(str(exc))
                    raise
                markdown = payload.get("message", {}).get("content", "")
            else:
                payload = CLIENTS[self.provider].request("POST", "/chat/completions", payload={"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}, timeout=180, capability="synthesis")
                choices = payload.get("choices") or []
                markdown = choices[0].get("message", {}).get("content", "") if choices else ""
                if (choices and choices[0].get("finish_reason") == "length"
                        and (not isinstance(markdown, str) or not markdown.strip())):
                    raise ValueError(
                        "The model reached its output token limit before returning a summary. "
                        "Increase the synthesis processor's Maximum output tokens setting or select another model."
                    )
            return markdown, payload.get("usage", {})
        response = synthesize_bounded(request, self.descriptor, model, complete, complete_metadata=lambda messages: complete(messages, metadata=True))
        response.warnings.extend(context_warnings)
        response.metadata.update(provider=self.provider, endpoint_type="ollama-native" if self.provider == "ollama" else "openai-compatible")
        return response




def _metadata_schema():
    from osii.processor_sdk import DocumentMetadata

    fields = ("descriptive_title", "title", "author", "date", "agency", "document_type")
    schema = DocumentMetadata.model_json_schema()
    schema["properties"] = {name: schema["properties"][name] for name in fields}
    schema["required"] = list(fields)
    return schema


class DocumentMetadataEnricher(Enricher):
    descriptor = ProcessorDescriptor(
        name="core.document-metadata", version="1.0.0", display_name="Suggest document metadata",
        description="Infer title, author and date from document text, with evidence for review.",
        kind=ProcessorKind.ENRICHER,
        capabilities=Capability(scope_types=["object"], output_kinds=["document_metadata"]),
        model_requirements={"chat": "required"},
    )

    def enrich(self, request: EnrichmentRequest) -> EnrichmentResponse:
        context = request.model_context
        if not context or not context.bindings.get("chat"):
            raise ValueError("Choose a chat model for metadata suggestions.")
        if len(request.scope.documents) != 1:
            raise ValueError("Choose one document for metadata suggestions.")
        document = request.scope.documents[0]
        text = document.text or ""
        alias = context.bindings["chat"]
        payload = {"model": alias, "messages": [{"role": "user", "content": metadata_prompt(text, "")}],
                   "max_tokens": 1600, "temperature": 0}
        if (model_connection(alias) or {}).get("type") == "ollama-local":
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "document_metadata", "schema": _metadata_schema()},
            }
        response = requests.post(context.gateway_url.rstrip("/") + "/chat/completions",
            headers={"Authorization": "Bearer " + context.token}, json=payload, timeout=180)
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        metadata = parse_document_metadata(content, text=text, model=context.bindings["chat"])
        rows = [{"field": field, **metadata[field]} for field in ("descriptive_title", "title", "author", "date", "agency", "document_type")]
        table = TableArtifactData(title="Metadata suggestions", columns=[TableColumn(key=key, label=label)
            for key, label in [("field", "Field"), ("value", "Suggestion"), ("qualifier", "Context"), ("evidence", "Evidence")]],
            rows=rows, row_provenance=[[ProvenanceRef(file_id=document.file_id)] for _ in rows])
        return EnrichmentResponse(request_id=request.request_id, processor=self.descriptor,
            artifacts=[Artifact(id="metadata", kind="document_metadata", media_type="application/json", standard_data=table,
                                metadata={"document_metadata": metadata, "suggestions_only": True})])


class JsonSchemaOutput(BaseModel):
    name: str
    schema_: dict[str, Any] = Field(alias="schema")
    strict: bool | None = None
    description: str | None = None


class JsonSchemaResponseFormat(BaseModel):
    type: Literal["json_schema"]
    json_schema: JsonSchemaOutput


class BasicResponseFormat(BaseModel):
    type: Literal["text", "json_object"]


class ChatRequest(BaseModel):
    model: str | None = None
    messages: list[dict[str, Any]] = Field(min_length=1)
    max_tokens: int = 900
    temperature: float | None = None


class GatewayChatRequest(ChatRequest):
    response_format: Annotated[
        JsonSchemaResponseFormat | BasicResponseFormat, Field(discriminator="type")
    ] | None = None


class GatewayEmbeddingRequest(BaseModel):
    model: str
    input: str | list[str]
    encoding_format: str | None = None


app = FastAPI(title="OSII Model Provider Bridge", version="0.1.0")
for provider in ("ollama", "openai"):
    app.mount(f"/{provider}/embedder", create_processor_app(ProviderEmbedder(provider)))
for provider in ("ollama", "openai"):
    app.mount(f"/{provider}/synthesizer", create_processor_app(ProviderSynthesizer(provider)))


app.mount("/metadata", create_processor_app(DocumentMetadataEnricher()))
app.mount("/file-topics", create_processor_app(FileTopics()))
app.mount("/file-summary", create_processor_app(FileSummary()))


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/providers")
def providers() -> dict[str, Any]:
    results: dict[str, Any] = {}
    for provider, client in CLIENTS.items():
        try:
            path = "/api/tags" if provider == "ollama" else "/models"
            payload = client.request("GET", path, timeout=8)
            models = payload.get("models") or payload.get("data") or []
            results[provider] = {"available": True, "models": [item.get("model") or item.get("name") or item.get("id") for item in models]}
        except Exception as exc:
            results[provider] = {"available": False, "models": [], "detail": str(exc)}
    return {"providers": results}


_GATEWAY_COUNTS: dict[str, int] = {}
_GATEWAY_REVOKED: dict[str, int] = {}
_GATEWAY_COUNTS_LOCK = threading.Lock()


def _gateway_claims(authorization: str | None) -> dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="A Model Gateway job token is required")
    try:
        claims = verify_model_gateway_token(authorization.split(" ", 1)[1].strip())
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    identifier = str(claims.get("jti") or "")
    with _GATEWAY_COUNTS_LOCK:
        now = int(time.time())
        for expired in [key for key, expiration in _GATEWAY_REVOKED.items() if expiration <= now]:
            _GATEWAY_REVOKED.pop(expired, None)
        if identifier in _GATEWAY_REVOKED:
            raise HTTPException(status_code=401, detail="Model Gateway job token is no longer active")
        count = _GATEWAY_COUNTS.get(identifier, 0) + 1
        if count > int(claims.get("max_requests", 64)):
            raise HTTPException(status_code=429, detail="Model Gateway request allowance exhausted")
        _GATEWAY_COUNTS[identifier] = count
    return claims


@app.post("/v1/tokens/revoke")
def revoke_gateway_token(authorization: str | None = Header(default=None)) -> dict[str, bool]:
    """End one job grant without accepting a broader administrative secret."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="A Model Gateway job token is required")
    try:
        claims = verify_model_gateway_token(authorization.split(" ", 1)[1].strip())
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    identifier = str(claims.get("jti") or "")
    with _GATEWAY_COUNTS_LOCK:
        _GATEWAY_REVOKED[identifier] = int(claims["exp"])
        _GATEWAY_COUNTS.pop(identifier, None)
    return {"revoked": True}


def _bound_connection(claims: dict[str, Any], capability: str, requested: str) -> tuple[str, dict[str, Any]]:
    alias = str(claims["bindings"].get(capability) or "")
    if not alias or requested != alias:
        raise HTTPException(status_code=403, detail=f"This job is not allowed to use {requested!r} for {capability}")
    connection = model_connection(alias)
    if connection is None:
        raise HTTPException(status_code=503, detail=f"Model connection {alias!r} is unavailable")
    if claims.get("bind_destination"):
        connection = gateway_destination(connection)
    expected = claims.get("connection_fingerprints", {}).get(capability)
    if expected and connection_fingerprint(connection) != expected:
        raise HTTPException(status_code=409, detail="This model changed since the job started. Start a new run.")
    if capability not in connection.get("capabilities", []):
        raise HTTPException(status_code=422, detail=f"Model connection {alias!r} does not support {capability}")
    return alias, connection


def _connection_client(connection: dict[str, Any]) -> ProviderHTTP:
    provider_type = str(connection.get("type") or "")
    provider = "ollama" if provider_type == "ollama-local" else "openai"
    client = ProviderHTTP(provider)
    configured_url = str(gateway_destination(connection).get("base_url") or "").rstrip("/")
    client._gateway_base_url = configured_url  # type: ignore[attr-defined]
    client._gateway_credential_env = str(connection.get("api_key_env") or "OPENAI_API_KEY")  # type: ignore[attr-defined]
    client._gateway_advanced = connection.get("advanced")  # type: ignore[attr-defined]
    return client


def _gateway_request(client: ProviderHTTP, method: str, path: str, *, payload: dict, timeout: float) -> dict:
    base_url = str(getattr(client, "_gateway_base_url", "") or client.configured_base_url()).rstrip("/")
    if not base_url:
        raise HTTPException(status_code=503, detail="The selected model connection has no endpoint URL")
    credential_env = str(getattr(client, "_gateway_credential_env", "") or "OPENAI_API_KEY")
    key = resolve_secret(credential_env)
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        send = partial(requests.request, method)
        if client.provider == "openai":
            response = request_openai(send, base_url, path, payload=payload, headers=headers,
                                      timeout=(3, timeout), advanced=getattr(client, "_gateway_advanced", None))
        else:
            response = send(f"{base_url}{path}", json=payload, headers=headers, timeout=(3, timeout))
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        if isinstance(exc, ModelRequestLimit) or (isinstance(exc, requests.HTTPError)
                                                 and exc.response is not None and exc.response.status_code == 429):
            raise HTTPException(
                status_code=429, detail=f"Selected model connection is rate limited: {exc}",
                headers={"x-should-retry": "false"},
            ) from exc
        if (
            client.provider == "ollama" and path == "/api/chat"
            and payload.get("truncate") is False
            and isinstance(exc, requests.HTTPError) and exc.response is not None
        ):
            raise_for_context_overflow(exc.response)
        if (
            isinstance(exc, requests.HTTPError)
            and exc.response is not None
            and exc.response.status_code in {400, 422}
            and (
                "format" in payload
                or (payload.get("response_format") or {}).get("type") in {"json_object", "json_schema"}
            )
        ):
            model = payload["model"]
            raise HTTPException(status_code=422, detail={
                "error": f"{model} rejected the structured output request (provider HTTP {exc.response.status_code}). Check the request or choose a model that supports JSON output.",
                "model": model,
                "provider_status": exc.response.status_code,
            }) from exc
        raise HTTPException(
            status_code=502, detail=f"Selected model connection failed: {exc}",
            headers={"x-should-retry": "false"} if getattr(client, "_gateway_advanced", None) else None,
        ) from exc


@app.get("/v1/models")
def gateway_models(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    claims = _gateway_claims(authorization)
    aliases = sorted(set(map(str, claims["bindings"].values())))
    return {"object": "list", "data": [{"id": alias, "object": "model", "owned_by": "osii"} for alias in aliases]}


@app.post("/v1/chat/completions")
def gateway_chat(
    request: GatewayChatRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    if not request.model:
        raise HTTPException(status_code=422, detail="model must be an OSII model connection name")
    claims = _gateway_claims(authorization)
    alias, connection = _bound_connection(claims, "chat", request.model)
    client = _connection_client(connection)
    actual_model = str(connection.get("model") or "")
    provider_type = str(connection.get("type") or "")
    response_format = request.response_format
    if provider_type == "ollama-local":
        options = {"num_predict": request.max_tokens}
        if request.temperature is not None:
            options["temperature"] = request.temperature
        provider_payload = {"model": actual_model, "messages": request.messages, "stream": False, "options": options}
        if isinstance(response_format, JsonSchemaResponseFormat):
            provider_payload["format"] = response_format.json_schema.schema_
        elif response_format and response_format.type == "json_object":
            provider_payload["format"] = "json"
        try:
            payload = complete_document_chat(
                lambda body: _gateway_request(client, "POST", "/api/chat", payload=body, timeout=180),
                provider_payload,
            )
        except OllamaPromptIncomplete as exc:
            raise HTTPException(status_code=422, detail={
                "code": "ollama_context_overflow", "error": str(exc),
            }) from exc
        content = payload.get("message", {}).get("content", "")
        result = {
            "id": f"chatcmpl-{uuid.uuid4().hex}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": payload.get("model") or actual_model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": payload.get("done_reason")}],
            "osii": {"connection": alias, "provider_type": provider_type},
        }
        prompt_tokens, completion_tokens = payload.get("prompt_eval_count"), payload.get("eval_count")
        if isinstance(prompt_tokens, int) and isinstance(completion_tokens, int):
            result["usage"] = {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            }
        return result
    provider_payload: dict[str, Any] = {
        "model": actual_model,
        "messages": request.messages,
        "max_tokens": request.max_tokens,
    }
    if request.temperature is not None:
        provider_payload["temperature"] = request.temperature
    if response_format is not None:
        provider_payload["response_format"] = response_format.model_dump(by_alias=True, exclude_none=True)
    payload = _gateway_request(client, "POST", "/chat/completions", payload=provider_payload, timeout=180)
    payload["osii"] = {"connection": alias, "provider_type": provider_type}
    return payload


@app.post("/v1/embeddings")
def gateway_embeddings(
    request: GatewayEmbeddingRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    claims = _gateway_claims(authorization)
    alias, connection = _bound_connection(claims, "embedding", request.model)
    client = _connection_client(connection)
    actual_model = str(connection.get("model") or "")
    values = [request.input] if isinstance(request.input, str) else request.input
    provider_type = str(connection.get("type") or "")
    if provider_type == "ollama-local":
        payload = _gateway_request(
            client,
            "POST",
            "/api/embed",
            payload={"model": actual_model, "input": values, "truncate": False},
            timeout=120,
        )
        rows = payload.get("embeddings") or []
        data = [{"object": "embedding", "index": index, "embedding": row} for index, row in enumerate(rows)]
        return {"object": "list", "model": actual_model, "data": data, "osii": {"connection": alias, "provider_type": provider_type}}
    provider_payload: dict[str, Any] = {"model": actual_model, "input": values}
    if request.encoding_format:
        provider_payload["encoding_format"] = request.encoding_format
    payload = _gateway_request(client, "POST", "/embeddings", payload=provider_payload, timeout=120)
    payload["osii"] = {"connection": alias, "provider_type": provider_type}
    return payload


@app.post("/{provider}/v1/chat/completions")
def chat(provider: str, request: ChatRequest,
         x_osii_no_retry: str | None = Header(default=None)) -> dict[str, Any]:
    if provider not in CLIENTS:
        raise HTTPException(status_code=404, detail="Unknown provider")
    model = request.model or _model(provider, "chat")
    if provider == "ollama":
        payload = CLIENTS[provider].request("POST", "/api/chat", payload={"model": model, "messages": request.messages, "stream": False}, timeout=180, capability="chat")
        content = payload.get("message", {}).get("content", "")
        return {"model": model, "provider": provider, "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}]}
    payload = CLIENTS[provider].request(
        "POST", "/chat/completions",
        payload={"model": model, "messages": request.messages, "max_tokens": request.max_tokens},
        timeout=180, capability="chat", **({"retry": False} if x_osii_no_retry == "1" else {}),
    )
    payload["provider"] = provider
    return payload
