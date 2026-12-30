from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from typing import Any

import requests
from osii.domain.catalog_db import list_semantic_indexes
from osii.domain.model_provider_config import ADAPTERS, active_connection, adapter_choice, processor_model, selected_processor
from osii.indexing.common import embeddings_meta_path
from osii.processors.remote import discover_remote_processors
from osii.domain.processing.processor_actions import builtin_enrichers, enricher_action
from osii.configuration import configured_tools, load_models_config, load_tools_config, model_connection, models_path, processors_path
from osii.domain.env_credentials import resolve_env_value
from osii.domain.processing.extractor_selection import NATIVE_EXTENSIONS, load_extractor_routes


CORE_SERVICES = {
    "local.native-text": "local-extractor",
    "local.tesseract-page-ocr": "local-tesseract",
    "local.extractive-preview": "local-synthesizer",
    "local.hashing": "local-embedder",
    "local.stats-keywords": "local-enricher",
}
CORE_IMPLEMENTATIONS = {
    "native_text": "osii-core/osii/extraction/native_text_extractor.py",
    "core.field-counts": "osii-core/osii/processors/field_counts.py",
    "stats_keywords": "osii-core/osii/enrichment/stats_keywords.py",
    "noun_adjective_ngrams": "osii-core/osii/enrichment/linguistic_examples.py",
    "entity_candidates": "osii-core/osii/enrichment/linguistic_examples.py",
}


def _desktop_embedder(identifier: str, endpoint: str | None) -> bool:
    bundled = os.getenv("OSII_BUNDLED_EMBEDDER_URL", "").rstrip("/")
    return bool(bundled and identifier == os.getenv("OSII_DEFAULT_EMBEDDER")
                and (endpoint or "").rstrip("/") == bundled)


def _processor_origin(
    item: dict[str, Any], registrations: list[dict[str, Any]], saved_tools: dict[str, Any],
) -> dict[str, str]:
    """Explain implementation and configuration separately from availability."""
    identifier = str(item["id"])
    if _desktop_embedder(identifier, item.get("base_url")):
        return {
            "label": "Bundled model",
            "description": "EmbeddingGemma runs offline on the CPU with OSII Standalone.",
            "implementation": "osii-processor-modules/embeddinggemma",
            "endpoint_source": "Desktop supervisor",
        }
    if identifier in CORE_SERVICES or identifier in CORE_IMPLEMENTATIONS:
        implementation = CORE_IMPLEMENTATIONS.get(identifier) or f"osii-core/services/{CORE_SERVICES[identifier]}"
        return {
            "label": "Bundled Core",
            "description": "OSII's own local implementation; no external model required.",
            "implementation": implementation,
            "configuration_file": str(processors_path()),
            "configuration_key": "routes / processor_settings",
        }
    if identifier == "pdf_default":
        return {
            "label": "Configured legacy adapter",
            "description": "An older model-backed PDF integration, not a bundled Nemotron model or a default service.",
            "implementation": "osii-core/osii/extraction/banyan_extractor.py",
            "endpoint_source": "NEMOTRON_BASE_URL (startup environment)",
            "configuration_file": str(processors_path()),
            "configuration_key": "routes.extractor / processor_settings.pdf_default",
        }
    if identifier.startswith(("ollama.", "openai.")):
        return {
            "label": "Model connection",
            "description": "OSII's bundled bridge calls a separately hosted model; the model is not included in Core.",
            "implementation": "osii-core/services/model-provider-bridge",
            "configuration_file": str(models_path()),
            "configuration_key": "models / defaults",
        }
    if identifier == "embedding":
        return {
            "label": "External embedding endpoint",
            "description": "Embedding API selected through startup settings, not a bundled model.",
            "endpoint_source": "OSII_EMBEDDING_BASE_URL / OSII_MODEL_BASE_URL and EMBEDDING_MODEL",
        }
    endpoint = str(item.get("base_url") or "").rstrip("/")
    for registration in registrations:
        if registration["base_url"] != endpoint or not endpoint:
            continue
        tool_id = str(registration["id"])
        saved = tool_id in saved_tools
        return {
            "label": "Configured processor" if saved else "Processor module",
            "description": "Separately deployed Processor API service." if saved else "Development registration supplied by OSII; availability depends on starting this optional service.",
            "implementation": registration.get("implementation") or ("Service descriptor at " + endpoint + "/v1/descriptor" if saved else "osii-core/osii/configuration.py: builtin_tools_config"),
            "manifest": registration.get("manifest_path"),
            "configuration_file": str(processors_path()),
            "configuration_key": f"tools.{tool_id} (saved override)" if not saved else f"tools.{tool_id}",
        }
    return {
        "label": "External endpoint",
        "description": "Discovered from a configured endpoint; this service is not identified as a bundled Core component.",
        "endpoint_source": "OSII_PROCESSORS (startup environment) or legacy endpoint registration",
    }


def _service_probe(url: str, *, timeout: float = 3.0) -> tuple[bool, str]:
    try:
        response = requests.get(url, timeout=timeout)
        if response.ok:
            return True, f"Connected ({response.status_code})"
        return False, f"HTTP {response.status_code}: {response.text[:160]}"
    except requests.RequestException as exc:
        return False, str(exc)


def _model_name_matches(installed: str, requested: str) -> bool:
    return (
        installed == requested
        or installed == f"{requested}:latest"
        or requested == f"{installed}:latest"
    )


def _ollama_model_status(model: str, base_url: str = "") -> tuple[bool, str]:
    """Distinguish a running OSII adapter from a usable Ollama model."""

    base_url = (base_url or os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")).rstrip("/")
    try:
        response = requests.get(f"{base_url}/api/tags", timeout=(3, 8))
        response.raise_for_status()
        rows = response.json().get("models") or []
        names = [
            str(item.get("model") or item.get("name") or "")
            for item in rows
            if isinstance(item, dict)
        ]
    except (requests.RequestException, ValueError, AttributeError) as exc:
        return False, (
            "OSII's Ollama adapter is running, but the separately installed Ollama "
            f"application is not reachable at {base_url}: {exc}"
        )
    if not any(_model_name_matches(name, model) for name in names):
        return False, (
            f"Ollama is running, but model '{model}' is not installed. "
            "Download it from Tools → AI models."
        )
    return True, f"Ollama is running and model '{model}' is installed."


def _embedding_probe(osii_root: Path | None = None) -> dict[str, Any]:
    selected = selected_processor("embedder", osii_root=osii_root)
    if selected:
        for descriptor in discover_remote_processors(include_errors=True):
            if descriptor.get("name") != selected:
                continue
            available = not descriptor.get("error")
            model = processor_model(selected, "embedder", osii_root=osii_root) or selected
            dimensions = None
            provider = selected
            detail = "Descriptor validated."
            connection = None
            if selected in {"openai.embedder", "ollama.embedder"}:
                try:
                    _, connection = active_connection("embedding", osii_root)
                except ValueError as error:
                    available, detail = False, str(error)
            if available and selected == "ollama.embedder":
                available, detail = _ollama_model_status(model, (connection or {}).get("base_url", ""))
            # Background readiness checks must leave the configured quota for work.
            advanced = (connection or {}).get("advanced")
            bounded_connection = isinstance(advanced, dict) and bool(advanced.get("limits"))
            if available and bounded_connection:
                detail = "Embedding adapter is reachable. Use Test in Model connections to check inference."
            elif available:
                try:
                    probe = requests.post(
                        f"{descriptor['base_url']}/v1/embed",
                        json={
                            "request_id": "readiness",
                            "inputs": [{"id": "probe", "text": "OSII readiness probe"}],
                        },
                        timeout=30 if selected == os.getenv("OSII_DEFAULT_EMBEDDER") else 8,
                    )
                    probe.raise_for_status()
                    payload = probe.json()
                    model = payload["model"]
                    provider = payload["processor"]["name"]
                    dimensions = payload["vectors"][0]["dimensions"]
                    detail = (
                        f"Descriptor and {dimensions}-dimensional vector validated."
                    )
                except (
                    requests.RequestException,
                    ValueError,
                    KeyError,
                    IndexError,
                ) as exc:
                    available = False
                    detail = f"Embedding operation test failed: {exc}"
            display_name = descriptor.get("display_name", selected)
            if model and not selected.startswith("local."):
                display_name = f"{display_name} · {model}"
            return {
                "id": selected,
                "display_name": display_name,
                "description": descriptor.get("description", "Configured embedding processor."),
                "descriptor": descriptor if not descriptor.get("error") else None,
                "kind": "embedder",
                "available": available,
                "detail": detail if available else descriptor.get("error", detail),
                "model": model,
                "provider": provider,
                "dimensions": dimensions,
                "base_url": descriptor.get("base_url"),
                "bundled": selected in CORE_SERVICES or _desktop_embedder(selected, descriptor.get("base_url")),
                "lexical": selected == "local.hashing",
            }
    base_url = (
        (os.getenv("OSII_EMBEDDING_BASE_URL") or os.getenv("OSII_MODEL_BASE_URL") or "")
        .strip()
        .rstrip("/")
    )
    model = os.getenv(
        "EMBEDDING_MODEL",
        "osii-local-hashing-v1",
    ).strip()
    if not base_url:
        return {
            "id": "embedding",
            "display_name": "Search embeddings",
            "kind": "embedder",
            "available": False,
            "detail": "No embedding endpoint is configured.",
            "model": model,
            "bundled": False,
        }

    try:
        response = requests.post(
            f"{base_url}/embeddings",
            json={
                "model": model,
                "input": ["OSII capability readiness probe"],
                "encoding_format": "float",
            },
            timeout=8,
        )
        response.raise_for_status()
        rows = response.json().get("data")
        available = bool(
            isinstance(rows, list)
            and rows
            and isinstance(rows[0].get("embedding"), list)
            and rows[0]["embedding"]
        )
        detail = (
            f"Connected to {base_url}"
            if available
            else "The endpoint responded without a usable embedding vector."
        )
    except (requests.RequestException, ValueError, AttributeError) as exc:
        available = False
        detail = f"Embedding test failed: {exc}"

    return {
        "id": "embedding",
        "display_name": "Search embeddings",
        "kind": "embedder",
        "available": available,
        "detail": detail,
        "model": model,
        "base_url": base_url,
        "bundled": False,
    }


def embedding_readiness(osii_root: Path | None = None) -> dict[str, Any]:
    """Return a tested view of the configured embedding capability."""

    return _embedding_probe(osii_root)


def language_model_readiness(osii_root: Path) -> dict[str, Any]:
    """Check the selected chat model's listing without issuing a paid generation."""
    alias = str(load_models_config(osii_root).get("defaults", {}).get("chat") or "")
    connection = model_connection(alias, osii_root) if alias else None
    result: dict[str, Any] = {"available": False, "connection": alias, "model": "", "detail": "Choose a default language connection in Intake & Setup."}
    if not connection or "chat" not in connection.get("capabilities", []):
        return result
    model = str(connection.get("model") or "").strip()
    base_url = str(connection.get("base_url") or "").rstrip("/")
    result.update({"model": model, "base_url": base_url})
    if not model or not base_url:
        result["detail"] = "The default language connection needs a URL and model name."
        return result
    ollama = connection.get("type") == "ollama-local"
    key, _ = resolve_env_value(str(connection.get("api_key_env") or ""))
    try:
        from osii.openai_transport import request_openai
        response = request_openai(
            requests.get, base_url, "/api/tags" if ollama else "/models",
            headers={"Authorization": f"Bearer {key}"} if key else {}, timeout=(3, 5),
            advanced=connection.get("advanced") if not ollama else None,
        )
        response.raise_for_status()
        payload = response.json()
        rows = payload.get("models" if ollama else "data") or []
        names = [str(row.get("model") or row.get("name") or "") if ollama else str(row.get("id") or "") for row in rows if isinstance(row, dict)]
        available = any(_model_name_matches(name, model) if ollama else name == model for name in names)
        result.update({"available": available, "detail": f"Model {model!r} is listed by the endpoint. Generation has not been tested." if available else f"Model {model!r} is not listed by this endpoint. Check its name and your access permissions."})
    except (requests.RequestException, ValueError, AttributeError) as exc:
        result["detail"] = f"Language connection check failed: {exc}"
    return result


def _registered_endpoints(osii_root: Path) -> list[dict[str, Any]]:
    records = []
    for tool_id, tool in configured_tools(osii_root).items():
        if not isinstance(tool, dict):
            continue
        runtime = tool.get("runtime") if isinstance(tool.get("runtime"), dict) else {}
        endpoint = str(runtime.get("endpoint") or "").rstrip("/")
        if endpoint:
            records.append({
                "id": tool_id,
                "processor_id": tool.get("processor_id"),
                "display_name": tool.get("display_name") or tool.get("processor_id") or tool_id,
                "kind": tool.get("kind"),
                "base_url": endpoint,
                "enabled": bool(tool.get("enabled", True)),
                "model_access": tool.get("model_access") or {"mode": "none"},
                **{key: tool[key] for key in ("manifest_path", "implementation", "aliases", "description", "capabilities", "config_schema", "readiness_path", "readiness_config") if key in tool},
            })
    return records


def intake_capability_readiness(osii_root: Path) -> dict[str, Any]:
    nemotron_url = os.getenv("NEMOTRON_BASE_URL", "").strip().rstrip("/")
    if nemotron_url:
        nemotron_available, nemotron_detail = _service_probe(
            f"{nemotron_url}/v1/models"
        )
    else:
        nemotron_available = False
        nemotron_detail = "NEMOTRON_BASE_URL is not configured."

    extractors = []
    nemotron_aliases = {"pdf_default", "banyan", "banyan_ingest", "banyan-extract"}
    configured_extractors = {
        name
        for route in load_extractor_routes()
        for name in [route.get("extractor"), *(route.get("fallbacks") or [])]
    }
    if nemotron_url or configured_extractors & nemotron_aliases:
        extractors.append(
            {
                "id": "pdf_default",
                "aliases": sorted(nemotron_aliases),
                "display_name": "Nemotron PDF parser",
                "description": "Model-backed page parsing for PDFs.",
                "available": nemotron_available,
                "detail": nemotron_detail,
                "bundled": False,
                "base_url": nemotron_url,
                "config_schema": {
                    "type": "object",
                    "properties": {
                        "temperature": {
                            "type": "number",
                            "title": "VLM temperature",
                            "description": "Controls sampling for the Nemotron page parser.",
                            "minimum": 0,
                            "maximum": 2,
                            "default": 0,
                        },
                        "page_limit": {
                            "type": "integer",
                            "title": "Page limit",
                            "description": "Optional demo/debug limit. Leave blank to process every page.",
                            "minimum": 1,
                        },
                    },
                    "additionalProperties": False,
                },
            }
        )

    registrations = _registered_endpoints(osii_root)
    external = []
    for endpoint in registrations:
        if not endpoint.get("enabled"):
            continue
        base_url = str(endpoint.get("base_url") or "").rstrip("/")
        available, detail = _service_probe(f"{base_url}/health")
        external.append(
            {
                **endpoint,
                "available": available,
                "detail": detail,
                "bundled": False,
            }
        )

    remote_by_kind: dict[str, list[dict[str, Any]]] = {
        kind: [] for kind in ("extractor", "synthesizer", "embedder", "enricher")
    }
    for descriptor in discover_remote_processors(include_errors=True):
        kind = descriptor.get("kind")
        if kind not in remote_by_kind:
            continue
        name = str(descriptor.get("name", descriptor.get("base_url")))
        expected = next((record for record in registrations if record.get("manifest_path") and record["base_url"] == descriptor.get("base_url") and record.get("enabled")), None)
        if expected and (name != expected["processor_id"] or kind != expected["kind"]):
            remote_by_kind[expected["kind"]].append({**expected, "id": expected["processor_id"],
                "available": False, "bundled": False,
                "detail": f"Processor descriptor does not match manifest: expected {expected['processor_id']} ({expected['kind']}), received {name} ({kind})."})
            continue
        model = (
            processor_model(name, kind, osii_root=osii_root)
            if kind in {"embedder", "synthesizer"}
            else ""
        )
        display_name = descriptor.get("display_name", descriptor.get("base_url"))
        if model:
            display_name = f"{display_name} · {model}"
        remote_by_kind[kind].append(
            {
                "id": name,
                "display_name": display_name,
                "description": descriptor.get("description", "Processor API service"),
                "kind": kind,
                "available": not descriptor.get("error"),
                "detail": "Descriptor validated."
                if not descriptor.get("error")
                else descriptor["error"],
                "base_url": descriptor.get("base_url"),
                "bundled": name in CORE_SERVICES or _desktop_embedder(name, descriptor.get("base_url")),
                "descriptor": descriptor if not descriptor.get("error") else None,
                **({"model": model} if model else {}),
            }
        )

    # A module can declare a deeper readiness check than adapter liveness.
    from urllib.parse import urlencode
    from osii.domain.processor_settings import processor_settings
    for registration in registrations:
        kind = registration.get("kind")
        if not registration.get("enabled") or kind not in remote_by_kind:
            continue
        name = registration.get("processor_id")
        item = next((item for item in remote_by_kind[kind] if item["id"] == name), None)
        if item is None:
            item = {**registration, "id": name, "available": False,
                "detail": "Processor descriptor unavailable. Start this module from Services or make dev.", "bundled": False}
            remote_by_kind[kind].append(item)
        item["aliases"] = registration.get("aliases", [])
        readiness_path = registration.get("readiness_path")
        if item["available"] and readiness_path:
            settings = processor_settings(osii_root, name)
            query = urlencode({key: settings[key] for key in registration.get("readiness_config", []) if key in settings})
            url = registration["base_url"] + readiness_path + ("?" + query if query else "")
            item["available"], item["detail"] = _service_probe(url)

    model_config = load_models_config(osii_root)
    for kind in ("synthesizer", "embedder"):
        for item in remote_by_kind[kind]:
            if item.get("id") not in ADAPTERS:
                continue
            choice = adapter_choice(item["id"], model_config)
            if choice["selected"] and not choice["active"]:
                item.update(available=False, detail="The model override is unavailable. Choose a model in Services.")
                continue
            model = str(item.get("model") or "").strip()
            if item.get("available") and model and item["id"].startswith("ollama."):
                address = model_config.get("models", {}).get(choice["active"], {}).get("base_url", "")
                item["available"], item["detail"] = _ollama_model_status(model, address)

    remote_extractor_ids = {item["id"] for item in remote_by_kind["extractor"]}
    if "local.native-text" not in remote_extractor_ids:
        extractors.insert(
            0,
            {
                "id": "native_text",
                "aliases": ["native_text", "local.native-text"],
                "capabilities": {"file_extensions": NATIVE_EXTENSIONS},
                "display_name": "Python text-layer PDF and Office extractor",
                "description": (
                    "Reads text already stored inside PDFs, Office documents, and "
                    "common text formats. It does not perform OCR."
                ),
                "available": True,
                "detail": "Using the compatibility implementation in OSII core.",
                "bundled": True,
            },
        )

    synthesizers = list(remote_by_kind["synthesizer"])

    embedding = embedding_readiness(osii_root)
    index_metadata: dict[str, Any] = {}
    try:
        index_metadata = tomllib.loads(
            embeddings_meta_path(osii_root).read_text(encoding="utf-8")
        ).get("embeddings", {})
    except (OSError, tomllib.TOMLDecodeError):
        pass
    if index_metadata and embedding.get("available"):
        expected_model = embedding.get("model")
        embedding["index_compatible"] = (
            index_metadata.get("model") == expected_model
            and index_metadata.get("provider") == embedding.get("provider")
            and index_metadata.get("dimension") == embedding.get("dimensions")
        )
        embedding["index_rebuild_required"] = not embedding["index_compatible"]
        embedding["indexed_model"] = index_metadata.get("model")
    elif embedding.get("available"):
        embedding["index_compatible"] = False
        embedding["index_rebuild_required"] = True

    embedders = [embedding] if embedding.get("id") else []
    known_embedder_ids = {item["id"] for item in embedders}
    embedders.extend(
        item
        for item in remote_by_kind["embedder"]
        if item["id"] not in known_embedder_ids
    )

    compatibility_enrichers = [
        {
            "id": "stats_keywords",
            "display_name": "Document statistics and frequent keywords",
            "kind": "enricher",
            "description": "Creates deterministic word counts and frequent-keyword artifacts from extracted text.",
            "available": True,
            "detail": "Python implementation inside OSII core; no model required.",
            "bundled": True,
        },
        {
            "id": "noun_adjective_ngrams",
            "display_name": "Noun/adjective phrase keywords",
            "kind": "enricher",
            "description": "Ranks recurring 2-, 3-, and 4-word noun/adjective phrases to provide a compact content snapshot.",
            "available": True,
            "detail": "Bundled local 2-, 3-, and 4-gram keyword snapshot; no model required.",
            "bundled": True,
        },
        {
            "id": "entity_candidates",
            "display_name": "Named entity candidates",
            "kind": "enricher",
            "description": "Finds grounded capitalized-name and acronym candidates without requiring a model download.",
            "available": True,
            "detail": "Bundled local capitalized-name and acronym candidates with grounded mentions.",
            "bundled": True,
        },
    ]
    from osii.enrichment.registry import local_enrichers

    for processor in local_enrichers():
        descriptor = processor.describe()
        known = next((item for item in compatibility_enrichers if item["id"] == processor.name), None)
        if known:
            known["descriptor"] = descriptor
        else:
            compatibility_enrichers.append({
                "id": processor.name, "kind": "enricher", "descriptor": descriptor,
                "display_name": descriptor["display_name"], "description": descriptor["description"],
                "available": True, "bundled": True, "detail": "Runs locally in Core.",
            })
    if any(
        item["id"] == "local.stats-keywords"
        for item in remote_by_kind["enricher"]
    ):
        compatibility_enrichers = [
            item for item in compatibility_enrichers if item["id"] != "stats_keywords"
        ]

    result = {
        "defaults": {
            "extractor": os.getenv("OSII_DEFAULT_EXTRACTOR", "native_text"),
            "synthesizer": selected_processor("synthesizer", osii_root=osii_root),
            "embedder": selected_processor("embedder", osii_root=osii_root),
            "enricher": os.getenv("OSII_DEFAULT_ENRICHER", "stats_keywords"),
        },
        "extractors": remote_by_kind["extractor"] + extractors,
        "synthesizers": synthesizers,
        "embedders": embedders,
        "enrichers": remote_by_kind["enricher"] + compatibility_enrichers,
        "external": external,
        "language_model": language_model_readiness(osii_root),
        "semantic_indexes": list_semantic_indexes(osii_root),
    }
    saved_tools = load_tools_config(osii_root).get("tools", {})
    builtins = builtin_enrichers()
    for group in ("extractors", "synthesizers", "embedders", "enrichers", "external"):
        for item in result[group]:
            item["origin"] = _processor_origin(item, registrations, saved_tools)
            if group == "enrichers":
                descriptor = item.get("descriptor") or builtins.get(item["id"])
                if descriptor:
                    item["action"] = enricher_action(descriptor)
                    item["descriptor"] = descriptor
    return result
