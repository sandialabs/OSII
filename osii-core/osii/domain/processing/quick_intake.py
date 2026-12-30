"""Profile-scoped verification for the standard intake flow."""

from copy import deepcopy
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
from threading import RLock
import uuid

from osii.configuration import load_models_config, model_connection, save_models_config
from osii.domain.env_credentials import resolve_env_value, write_env_value
from osii.domain.model_provider_config import ADAPTERS, active_connection, adapter_choice, selected_model, selected_processor
from osii.domain.processing.defaults import configured_intake_defaults
from osii.domain.processing.extractor_selection import default_extractor_routes
from osii.domain.processing.model_probe import probe_model
from osii.domain.storage.atomic import atomic_write_text
from osii.processor_sdk.diagnostics import redact

FLOW_ID = "quick-start"
LOCAL_FLOW_ID = "quick-start:local"
ROLES = {"embedding": ("embedding",), "language": ("chat", "synthesis")}
SIMPLE_FLOWS = {
    FLOW_ID: frozenset(ROLES),
    LOCAL_FLOW_ID: frozenset(),
    **{f"{FLOW_ID}:{role}": frozenset([role]) for role in ROLES},
}
_WRITE_LOCK = RLock()


def _path(root: Path) -> Path:
    return root / "state" / "quick-intake.json"


def _read(root: Path) -> dict:
    try:
        value = json.loads(_path(root).read_text(encoding="utf-8"))
        if isinstance(value, dict) and isinstance(value.get("salt"), str) and isinstance(value.get("checks"), dict):
            return value
    except (OSError, ValueError):
        pass
    return {"salt": secrets.token_hex(32), "checks": {}}


def _target(root: Path, capability: str, *, saved_alias: str = "") -> dict | None:
    if saved_alias:
        alias, connection = saved_alias, model_connection(saved_alias, root)
    else:
        try:
            alias, connection = active_connection(capability, root)
        except ValueError:
            return None
    if connection and connection.get("enabled", True) and capability in connection.get("capabilities", []):
        model, address = connection.get("model"), connection.get("base_url")
        if model and address and (capability != "embedding" or model != "osii-local-hashing-v1"):
            protocol = "ollama" if connection.get("type") == "ollama-local" else "openai"
            key = "" if protocol == "ollama" else resolve_env_value(connection.get("api_key_env") or "OPENAI_API_KEY")[0]
            return {"alias": alias, "model": model, "endpoint": address, "protocol": protocol, "key": key,
                    **({"advanced": connection["advanced"]} if connection.get("advanced") else {})}
    if capability == "embedding" and not alias:
        address = os.getenv("OSII_BUNDLED_EMBEDDER_URL", "").rstrip("/")
        processor = selected_processor("embedder", osii_root=root)
        if address and processor and processor != "local.hashing":
            return {"alias": processor, "model": selected_model("embedder", osii_root=root),
                    "endpoint": address, "protocol": "bundled", "key": ""}
    return None


def _targets(root: Path, role: str) -> list[dict]:
    result = [_target(root, capability) for capability in ROLES[role]]
    return [target for target in result if target] if all(result) else []


def _stamp(targets: list[dict], salt: str) -> str:
    return hmac.new(salt.encode(), json.dumps(targets, sort_keys=True).encode(), hashlib.sha256).hexdigest()


def status(root: Path) -> dict:
    saved = _read(root)
    config = load_models_config(root)
    roles = {}
    for role in ROLES:
        targets = _targets(root, role)
        recorded = saved["checks"].get(role) or {}
        checks = recorded.get("by_model", {})
        results = [checks.get(target["alias"], {}) for target in targets]
        current = [result for target, result in zip(targets, results)
                   if result.get("stamp") == _stamp([target], saved["salt"])]
        failed = next((result for result in current if not result["ok"]), None)
        if not targets:
            state, detail = "needs_connection", None
        elif failed:
            state, detail = "failed", failed.get("detail")
        elif len(current) == len(targets):
            state, detail = "ready", current[-1].get("detail")
        elif not checks and recorded.get("stamp") == _stamp(targets, saved["salt"]):
            # Profiles verified before per-processor choices used one check for the role.
            state, detail = ("ready" if recorded.get("ok") else "failed"), recorded.get("detail")
        else:
            state, detail = "needs_test", None
        roles[role] = {
            "state": state,
            "models": list(dict.fromkeys(target["model"] for target in targets)),
            "bundled": any(target["protocol"] == "bundled" for target in targets),
            "detail": detail,
        }
        # Keep the shared choice visible even when the active intake processor is pinned.
        name = selected_processor("embedder" if role == "embedding" else "synthesizer", osii_root=root)
        if name in ADAPTERS:
            choice = adapter_choice(name, config)
            if choice["selected"]:
                models = config.get("models", {})
                default = config.get("defaults", {}).get(ROLES[role][0])
                roles[role]["override"] = {
                    "default": models.get(default, {}).get("model"),
                    "model": models.get(choice["active"], {}).get("model"),
                }
    verified = {role for role, value in roles.items() if value["state"] == "ready"}
    flow_id = next(identifier for identifier, required in SIMPLE_FLOWS.items() if required == verified)
    return {"ready": bool(verified), "flow_id": flow_id, **roles}


def _record(root: Path, role: str, targets: list[dict], result: dict, *, saved_alias: str = "") -> None:
    """Remember only tested connections, so pinning one cannot verify a different model."""
    with _WRITE_LOCK:
        current = ([_target(root, ROLES[role][0], saved_alias=saved_alias)] if saved_alias
                   else _targets(root, role))
        if any(target not in current for target in targets):
            raise ValueError("The model settings changed during the check. Try again.")
        saved = _read(root)
        checks = saved["checks"].setdefault(role, {}).setdefault("by_model", {})
        for target in targets:
            checks[target["alias"]] = {
                "stamp": _stamp([target], saved["salt"]),
                "ok": result["ok"],
                "detail": result.get("detail"),
            }
        atomic_write_text(_path(root), json.dumps(saved))


def probe_saved_model(root: Path, endpoint: str, protocol: str, key: str,
                      model: str, capability: str, advanced: dict | None) -> dict:
    """An explicit Setup or Services test also verifies an identical active intake role."""
    role = "embedding" if capability == "embedding" else "language"
    targets = _targets(root, role)
    result = probe_model(endpoint, protocol, key, model, capability, advanced=advanced)
    matching = [item for item in targets
                if (item["endpoint"], item["protocol"], item["key"], item["model"], item.get("advanced")) ==
                (endpoint, protocol, key, model, advanced)]
    if matching:
        _record(root, role, matching, result)
    return result


def check(root: Path, role: str) -> dict:
    targets = _targets(root, role)
    if not targets:
        raise ValueError("Connect a model before checking it.")
    unique = {}
    for target in targets:
        key = (target["model"], target["endpoint"], target["protocol"], target["key"],
               json.dumps(target.get("advanced"), sort_keys=True))
        unique.setdefault(key, []).append(target)
    for group in unique.values():
        target = group[0]
        if target["protocol"] == "bundled":
            from osii.domain.processing.capability_readiness import embedding_readiness
            readiness = embedding_readiness(root)
            result = {"ok": readiness.get("available", False), "detail": readiness.get("detail")}
        else:
            result = probe_model(target["endpoint"], target["protocol"], target["key"],
                                 target["model"], "embedding" if role == "embedding" else "chat",
                                 **({"advanced": target["advanced"]} if target.get("advanced") else {}))
        _record(root, role, group, result)
        if not result["ok"]:
            break
    return status(root)


def check_bundled_at_startup(root: Path) -> None:
    if status(root)["embedding"]["bundled"]:
        try:
            check(root, "embedding")
        except (OSError, ValueError):
            # The app can still show the failed or unverified role and offer a retry.
            pass


def connect(root: Path, role: str, *, model: str, protocol: str, endpoint: str, key: str,
            provider_id: str = "", display_name: str = "") -> dict:
    if role == "embedding" and model == "osii-local-hashing-v1":
        raise ValueError("Choose an embedding model for AI-powered search.")
    before = deepcopy(load_models_config(root))
    existing = model_connection(provider_id, root) if provider_id else None
    if provider_id and not existing:
        raise ValueError("The saved connection could not be found.")
    credential = existing.get("api_key_env", "") if existing else ""
    if existing:
        endpoint = existing["base_url"]
        protocol = "ollama" if existing["type"] == "ollama-local" else "openai"
        display_name = existing.get("display_name") or display_name
        key = resolve_env_value(credential or "OPENAI_API_KEY")[0] if protocol == "openai" else ""
        if not credential and key:
            credential = "OPENAI_API_KEY"
    advanced = (existing or {}).get("advanced")
    result = probe_model(endpoint, protocol, key, model, "embedding" if role == "embedding" else "chat",
                         **({"advanced": advanced} if advanced else {}))
    if not result["ok"]:
        # A new key has not entered the credential store yet.
        error = result.get("detail") or "The model did not pass its test."
        raise ValueError(redact(error.replace(key, "[REDACTED]") if key else error))
    alias = "quick-" + uuid.uuid4().hex[:16]  # keep existing named models and independent defaults
    with _WRITE_LOCK:
        if load_models_config(root) != before:
            raise ValueError("The model settings changed during the test. Try again.")
        if not existing and protocol == "openai":
            credential = "OSII_" + alias.upper().replace("-", "_") + "_API_KEY"
            if key:
                write_env_value(credential, key)
        entry = {
            "type": "ollama-local" if protocol == "ollama" else "openai-compatible",
            "base_url": endpoint, "model": model, "enabled": True,
            "capabilities": list(ROLES[role]), "display_name": display_name,
        }
        if credential:
            entry["api_key_env"] = credential
        if advanced:
            entry["advanced"] = advanced
        # The connection editor groups a provider and its separate embedding alias.
        # Selecting a saved model should only change defaults, preserving its settings.
        saved = before.setdefault("models", {})
        for name in (provider_id, f"{provider_id}-embedding") if provider_id else ():
            candidate = saved.get(name, {})
            if (candidate.get("enabled", True)
                    and all(candidate.get(field) == entry.get(field)
                            for field in ("type", "base_url", "model", "api_key_env", "advanced"))
                    and set(ROLES[role]).issubset(candidate.get("capabilities", []))):
                alias = name
                break
        else:
            saved[alias] = entry
        before.setdefault("defaults", {}).update({capability: alias for capability in ROLES[role]})
        save_models_config(before)
        target = _target(root, ROLES[role][0], saved_alias=alias)
        if not target or target["key"] != key:
            raise ValueError("The credential changed during the test. Check the saved connection.")
        _record(root, role, [target], result, saved_alias=alias)
    return status(root)


def flow(root: Path, identifier: str = FLOW_ID) -> dict:
    defaults = configured_intake_defaults()
    required = SIMPLE_FLOWS[identifier]
    if required:
        current = status(root)
        if any(current[role]["state"] != "ready" for role in required):
            raise ValueError("Test the selected models before processing files in Simple intake.")
    return {
        "id": identifier,
        "name": "Standard intake" if required else "Read text",
        "routes": default_extractor_routes(),
        "synthesizer_name": selected_processor("synthesizer", osii_root=root) if "language" in required else None,
        "enricher_name": "local.stats-keywords" if required else None,
        "build_embeddings": "embedding" in required,
        "chunk_size": defaults["chunk_size"], "chunk_overlap": defaults["chunk_overlap"],
    }
