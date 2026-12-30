"""Small signed, short-lived grants for the internal Model Gateway."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from typing import Any


def _secret() -> bytes:
    return os.getenv("OSII_MODEL_GATEWAY_SECRET", "osii-local-development").encode("utf-8")


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def gateway_destination(connection: dict) -> dict:
    """Resolve the same Ollama override for user confirmation and gateway dispatch."""
    override = os.getenv("OLLAMA_BASE_URL", "").strip()
    if connection.get("type") == "ollama-local" and override:
        return {**connection, "base_url": override.rstrip("/")}
    return connection


def connection_fingerprint(connection: dict | None) -> str:
    """Bind the model and request settings, allowing operators to tune transport."""
    binding = connection
    if connection and isinstance(connection.get("advanced"), dict):
        binding = {**connection}
        advanced = {key: value for key, value in binding.pop("advanced").items()
                    if key not in {"limits", "connect_timeout_seconds", "read_timeout_seconds"}}
        if advanced:
            binding["advanced"] = advanced
    return hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest()


def issue_model_gateway_token(
    *,
    tool_id: str,
    job_id: str,
    bindings: dict[str, str],
    ttl_seconds: int = 900,
    max_requests: int = 64,
    connection_fingerprints: dict[str, str] | None = None,
    bind_destination: bool = False,
) -> str:
    now = int(time.time())
    claims = {
        "v": 1,
        "jti": uuid.uuid4().hex,
        "tool": tool_id,
        "job": job_id,
        "bindings": bindings,
        "connection_fingerprints": connection_fingerprints or {},
        "iat": now,
        "exp": now + ttl_seconds,
        "max_requests": max_requests,
    }
    if bind_destination:
        claims["bind_destination"] = True
    payload = _encode(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = _encode(hmac.new(_secret(), payload.encode("ascii"), hashlib.sha256).digest())
    return f"{payload}.{signature}"


def verify_model_gateway_token(token: str) -> dict[str, Any]:
    try:
        payload, signature = token.split(".", 1)
        expected = _encode(hmac.new(_secret(), payload.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            raise ValueError("invalid signature")
        claims = json.loads(_decode(payload))
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("Invalid Model Gateway token") from exc
    if not isinstance(claims, dict) or int(claims.get("exp", 0)) <= int(time.time()):
        raise ValueError("Model Gateway token has expired")
    if not isinstance(claims.get("bindings"), dict):
        raise ValueError("Model Gateway token has no model bindings")
    return claims
