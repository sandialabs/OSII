from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from osii.configuration import load_models_config, load_tools_config, model_choice, model_connection, processors_path

DEFAULT_OLLAMA_EMBEDDING_MODEL = "all-minilm"
DEFAULT_OLLAMA_CHAT_MODEL = "llama3.2:1b"

_CAPABILITY_FIELDS = {
    "embedder": "embedding_model",
    "synthesizer": "synthesis_model",
}

_PROCESSOR_NAMES = {
    ("ollama", "embedder"): "ollama.embedder",
    ("ollama", "synthesizer"): "ollama.synthesizer",
    ("openai", "embedder"): "openai.embedder",
    ("openai", "synthesizer"): "openai.synthesizer",
}


# Provider adapters call their own protocol directly. SDK processors declare
# their compatible roles in a descriptor and use the Model Gateway.
ADAPTERS = {
    name: ("embedding" if kind == "embedder" else "synthesis",
           "ollama-local" if provider == "ollama" else "openai-compatible")
    for (provider, kind), name in _PROCESSOR_NAMES.items()
}


def adapter_choice(name: str, configuration: dict) -> dict:
    capability, protocol = ADAPTERS[name]
    saved = load_tools_config().get("processor_models", {}) if processors_path().exists() else {}
    return model_choice(name, capability, configuration, saved.get(name, {}), protocol=protocol)


def adapter_alias(name: str, configuration: dict) -> str:
    choice = adapter_choice(name, configuration)
    if choice["selected"] and not choice["active"]:
        raise ValueError(f"The model override for {name} is unavailable. Choose a model in Services.")
    return choice["active"]


def active_connection(capability: str, osii_root: Path | None = None) -> tuple[str, dict]:
    """Resolve the adapter selected by Intake, including a processor-specific override."""
    configuration = load_models_config(osii_root)
    alias = str(configuration.get("defaults", {}).get(capability) or "")
    models = configuration.get("models", {})
    connection = models.get(alias) or {}
    if not connection.get("enabled", True):
        return "", {}
    if capability in {"embedding", "synthesis"} and connection:
        provider = "ollama" if connection.get("type") == "ollama-local" else "openai"
        name = _PROCESSOR_NAMES[provider, "embedder" if capability == "embedding" else "synthesizer"]
        alias = adapter_alias(name, configuration)
        connection = models.get(alias) or {}
    return alias, connection


def configured_osii_root() -> Path:
    return Path(os.getenv("OSII_ROOT", "./osii-data/.osii")).expanduser().resolve()


def provider_config_path(osii_root: Path | None = None) -> Path:
    return (osii_root or configured_osii_root()) / "state" / "model_providers.json"


def load_provider_records(osii_root: Path | None = None) -> list[dict[str, Any]] | None:
    """Return None when no explicit provider decision has been persisted."""
    path = provider_config_path(osii_root)
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return value if isinstance(value, list) else []


def enabled_providers(osii_root: Path | None = None) -> list[dict[str, Any]]:
    records = load_provider_records(osii_root) or []
    return sorted(
        (item for item in records if item.get("enabled")),
        key=lambda item: (int(item.get("priority", 100)), str(item.get("id", ""))),
    )


def selected_processor(
    capability: str,
    *,
    osii_root: Path | None = None,
) -> str:
    configuration = load_models_config(osii_root)
    defaults = configuration.get("defaults", {})
    config_capability = "embedding" if capability == "embedder" else "synthesis"
    alias = str(defaults.get(config_capability) or "")
    connection = model_connection(alias, osii_root) if alias else None
    if connection:
        provider_type = str(connection.get("type") or "")
        provider = "ollama" if provider_type == "ollama-local" else "openai"
        return _PROCESSOR_NAMES.get((provider, capability), "")
    if capability == "embedder":
        return os.getenv("OSII_DEFAULT_EMBEDDER", "").strip() or "local.hashing"
    return "local.extractive-preview"


def selected_model(
    capability: str,
    *,
    osii_root: Path | None = None,
) -> str:
    try:
        _, connection = active_connection("embedding" if capability == "embedder" else "synthesis", osii_root)
    except ValueError:
        # Allow the dashboard to load so a stale override can be repaired.
        return ""
    if connection:
        return str(connection.get("model") or "")
    if capability == "embedder":
        processor = os.getenv("OSII_DEFAULT_EMBEDDER", "").strip()
        if processor:
            return os.getenv("EMBEDDING_MODEL", "").strip() or processor
        return "osii-local-hashing-v1"
    return ""


def processor_model(
    processor_name: str,
    capability: str,
    *,
    osii_root: Path | None = None,
) -> str:
    """Return the configured model for one provider-backed processor."""
    provider_type = next(
        (
            provider
            for (provider, kind), name in _PROCESSOR_NAMES.items()
            if kind == capability and name == processor_name
        ),
        "",
    )
    if not provider_type:
        return ""

    configuration = load_models_config(osii_root)
    choice = adapter_choice(processor_name, configuration)
    if choice["selected"] and not choice["active"]:
        return ""
    if choice["active"]:
        return str(configuration["models"][choice["active"]]["model"])

    field = _CAPABILITY_FIELDS[capability]
    records = load_provider_records(osii_root)
    if records is not None:
        for provider in enabled_providers(osii_root):
            if str(provider.get("type") or "") != provider_type:
                continue
            configured = str(provider.get(field) or "").strip()
            if configured:
                return configured
            break

    if provider_type == "ollama":
        if capability == "embedder":
            return (
                os.getenv(
                    "OLLAMA_EMBEDDING_MODEL", DEFAULT_OLLAMA_EMBEDDING_MODEL
                ).strip()
                or DEFAULT_OLLAMA_EMBEDDING_MODEL
            )
        return (
            os.getenv(
                "OLLAMA_SYNTHESIS_MODEL",
                os.getenv("OLLAMA_CHAT_MODEL", DEFAULT_OLLAMA_CHAT_MODEL),
            ).strip()
            or DEFAULT_OLLAMA_CHAT_MODEL
        )
    if provider_type == "openai":
        if capability == "embedder":
            return os.getenv("OPENAI_EMBEDDING_MODEL", "").strip()
        return os.getenv("OPENAI_SYNTHESIS_MODEL", "").strip()
    return ""
