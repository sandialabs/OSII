"""Optional OpenAI-compatible connection controls stored in models.toml."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class _Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class RequestLimits(_Settings):
    requests_per_second: int | None = Field(None, ge=1, le=100_000)
    requests_per_minute: int | None = Field(None, ge=1, le=10_000_000)
    requests_per_day: int | None = Field(None, ge=1, le=100_000_000)
    tokens_per_minute: int | None = Field(None, ge=1, le=10_000_000_000)
    tokens_per_day: int | None = Field(None, ge=1, le=100_000_000_000)
    max_concurrent_requests: int | None = Field(None, ge=1, le=1024)
    wait_seconds: float = Field(30, ge=0, le=300)
    max_retries: int = Field(0, ge=0, le=6)
    retry_server_errors: bool = False
    retry_base_seconds: float = Field(1, gt=0, le=60)
    retry_max_seconds: float = Field(20, gt=0, le=300)

    def windows(self):
        return ((1, self.requests_per_second, None, "second"),
                (60, self.requests_per_minute, self.tokens_per_minute, "minute"),
                (86_400, self.requests_per_day, self.tokens_per_day, "day"))


_CHAT_FIELDS = {
    "model", "messages", "max_tokens", "max_completion_tokens", "response_format",
    "stream", "stream_options", "n", "modalities", "audio", "tools", "tool_choice",
    "functions", "function_call", "parallel_tool_calls", "web_search_options",
    "temperature", "top_p", "presence_penalty", "frequency_penalty", "seed",
    "reasoning_effort", "verbosity", "service_tier", "store",
}
_EMBEDDING_FIELDS = {"model", "input", "encoding_format", "dimensions"}


def _extra_json(value: str, reserved: set[str]) -> str:
    if not value.strip():
        return ""
    try:
        parsed = json.loads(value)
        canonical = json.dumps(parsed, ensure_ascii=False, allow_nan=False, sort_keys=True)
    except (ValueError, RecursionError):
        raise ValueError("Enter a JSON object with finite values.") from None
    if not isinstance(parsed, dict):
        raise ValueError("Enter a JSON object.")
    blocked = reserved.intersection(parsed)
    if blocked:
        raise ValueError("Managed request fields belong to OSII or the dedicated controls.")
    return canonical


class ChatOptions(_Settings):
    max_output_tokens: int | None = Field(None, ge=1, le=2_000_000)
    token_parameter: Literal["max_tokens", "max_completion_tokens"] | None = None
    temperature: float | None = Field(None, ge=0, le=2)
    top_p: float | None = Field(None, ge=0, le=1)
    presence_penalty: float | None = Field(None, ge=-2, le=2)
    frequency_penalty: float | None = Field(None, ge=-2, le=2)
    seed: int | None = Field(None, ge=-(2**31), le=2**31 - 1)
    reasoning_effort: str | None = Field(None, pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    verbosity: Literal["low", "medium", "high"] | None = None
    service_tier: str | None = Field(None, pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    store: bool | None = None
    extra_json: str = Field("", max_length=16_384)

    @field_validator("extra_json")
    @classmethod
    def extra_request_fields(cls, value: str) -> str:
        return _extra_json(value, _CHAT_FIELDS)


class EmbeddingOptions(_Settings):
    dimensions: int | None = Field(None, ge=1, le=65_536)
    extra_json: str = Field("", max_length=16_384)

    @field_validator("extra_json")
    @classmethod
    def extra_request_fields(cls, value: str) -> str:
        return _extra_json(value, _EMBEDDING_FIELDS)


class OpenAISettings(_Settings):
    limits: RequestLimits = Field(default_factory=RequestLimits)
    chat: ChatOptions = Field(default_factory=ChatOptions)
    embeddings: EmbeddingOptions = Field(default_factory=EmbeddingOptions)
    connect_timeout_seconds: float | None = Field(None, gt=0, le=60)
    read_timeout_seconds: float | None = Field(None, gt=0, le=600)
    organization: str | None = Field(None, pattern=r"^[a-zA-Z0-9_.-]{1,200}$")
    project: str | None = Field(None, pattern=r"^[a-zA-Z0-9_.-]{1,200}$")

    def persisted(self) -> dict:
        return self.model_dump(exclude_defaults=True, exclude_none=True)

    def prepare(self, path: str, payload: dict, headers: dict) -> tuple[dict, dict]:
        headers = dict(headers)
        if self.organization:
            headers["OpenAI-Organization"] = self.organization
        if self.project:
            headers["OpenAI-Project"] = self.project
        if path == "/chat/completions":
            options = self.chat.model_dump(
                exclude_none=True, exclude={"extra_json", "token_parameter", "max_output_tokens"}
            )
            body = {**json.loads(self.chat.extra_json or "{}"), **payload, **options}
            if self.chat.token_parameter or self.chat.max_output_tokens:
                current_field = "max_completion_tokens" if "max_completion_tokens" in body else "max_tokens"
                budget = body.pop(current_field, None)
                body.pop("max_tokens" if current_field == "max_completion_tokens" else "max_completion_tokens", None)
                if self.chat.max_output_tokens is not None:
                    budget = min(budget, self.chat.max_output_tokens) if budget else self.chat.max_output_tokens
                if budget:
                    body[self.chat.token_parameter or current_field] = budget
            return body, headers
        if path == "/embeddings":
            body = {**json.loads(self.embeddings.extra_json or "{}"), **payload}
            if self.embeddings.dimensions is not None:
                body["dimensions"] = self.embeddings.dimensions
            return body, headers
        return payload, headers


def parse_openai_settings(value: object = None) -> OpenAISettings:
    try:
        return OpenAISettings.model_validate({} if value is None else value)
    except ValidationError as exc:
        problems = []
        for item in exc.errors(include_input=False, include_url=False, include_context=False):
            location = ".".join(str(part) for part in item["loc"] if str(part).isidentifier())
            problems.append(f"{location or 'settings'}: {item['msg']}")
        raise ValueError("Invalid advanced API settings. " + " ".join(problems)) from None


def embedding_settings_digest(advanced: dict | None) -> str | None:
    options = parse_openai_settings(advanced).embeddings.model_dump(exclude_defaults=True)
    if not options:
        return None
    return "openai-options:" + hashlib.sha256(json.dumps(options, sort_keys=True).encode()).hexdigest()
