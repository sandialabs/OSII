"""Per-profile, non-secret model, processor, and routing configuration."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile
import tomllib
from typing import Any

import tomli_w
import yaml


CONFIG_VERSION = 1
ARCHIVED_EXTRACTOR_IDS = frozenset({"tika", "tika_catchall", "tika-catchall"})
DEFAULT_PROFILE = "development"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MINILM = "all-minilm"
DEFAULT_LANGUAGE_MODEL = "llama3.2:1b"
_CONFIG_CACHE: dict[Path, dict[str, Any]] = {}
_CONFIG_ERRORS: dict[Path, str] = {}


def config_directory() -> Path:
    """Use an explicit deployment workspace or keep source development in its checkout."""
    explicit = os.getenv("OSII_CONFIG_DIR", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    checkout = Path(__file__).resolve().parents[2]
    workspace = checkout if (checkout / "compose.yaml").is_file() else Path.cwd()
    runtime = Path(os.getenv("OSII_RUNTIME_DIR", "osii-data")).expanduser()
    if not runtime.is_absolute():
        runtime = workspace / runtime
    return (runtime / "config").resolve()


def models_path() -> Path:
    return config_directory() / "models.toml"


def processors_path() -> Path:
    return config_directory() / "processors.toml"


def secrets_path() -> Path:
    return config_directory() / "secrets.env"


def active_profile() -> str:
    return os.getenv("OSII_ACTIVE_PROFILE", DEFAULT_PROFILE).strip() or DEFAULT_PROFILE


def default_models_config() -> dict[str, Any]:
    """Seed a new profile from workstation defaults; saved profiles remain authoritative."""
    if os.getenv("OSII_STANDALONE") == "1":
        return {"version": CONFIG_VERSION, "models": {}, "defaults": {}}
    ollama_url = os.getenv("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL).rstrip("/")
    config: dict[str, Any] = {
        "version": CONFIG_VERSION,
        "models": {
            "base": {
                "type": "ollama-local",
                "base_url": ollama_url,
                "model": os.getenv("OLLAMA_CHAT_MODEL", DEFAULT_LANGUAGE_MODEL),
                "capabilities": ["chat", "synthesis"],
                "enabled": True,
            },
            "minilm": {
                "type": "ollama-local",
                "base_url": ollama_url,
                "model": os.getenv("OLLAMA_EMBEDDING_MODEL", DEFAULT_MINILM),
                "capabilities": ["embedding"],
                "enabled": True,
            },
        },
        "defaults": {"chat": "base", "synthesis": "base", "embedding": "minilm"},
    }
    from osii.model_endpoints import endpoint_from_environment

    for capability, alias in (("chat", "openai-compatible"), ("embedding", "openai-compatible-embedding")):
        endpoint = endpoint_from_environment(capability, resolve_credentials=False)
        if not endpoint.base_url:
            continue
        model = endpoint.model
        if capability == "chat" and not model:
            model = os.getenv("OPENAI_SYNTHESIS_MODEL", "").strip()
        capabilities = ["chat", "synthesis"] if capability == "chat" else ["embedding"]
        config["models"][alias] = {
            "type": "openai-compatible", "base_url": endpoint.base_url,
            "api_key_env": endpoint.credential_env, "enabled": True, "priority": 10,
            "model": model, "capabilities": capabilities if model else [],
        }
        if model:
            for name in capabilities:
                config["defaults"][name] = alias
    if os.getenv("OSII_DEFAULT_EMBEDDER", "").strip():
        config["defaults"].pop("embedding", None)
    return config


def builtin_tools_config() -> dict[str, Any]:
    """Core registrations plus metadata discovered from processor manifests."""
    from osii.processor_modules import active_processors, modules_directory
    bridge_url = os.getenv("OSII_MODEL_BRIDGE_URL") or f"http://127.0.0.1:{os.getenv('OSII_MODEL_BRIDGE_PORT', '8095')}"
    tools = {
        name: {
            "enabled": True, "processor_id": f"core.{name}",
            "kind": "synthesizer" if name == "file-summary" else "enricher",
            "runtime": {"endpoint": bridge_url.rstrip("/") + "/" + endpoint},
            "model_access": {"mode": "gateway", "bindings": {}},
            "model_requirements": {"chat": "required"},
        }
        for name, endpoint in (("document-metadata", "metadata"), ("file-topics", "file-topics"),
                               ("file-summary", "file-summary"))
    }
    for processor in active_processors(modules_directory(), os.environ):
        if processor.registration_id in tools or processor.processor_id in {t["processor_id"] for t in tools.values()}:
            from osii.processor_modules import ModuleManifestError
            raise ModuleManifestError(f"{processor.manifest}: registration conflicts with a Core processor")
        tools[processor.registration_id] = processor.registration(os.environ)
    return {"version": CONFIG_VERSION, "tools": tools}


def default_tools_config() -> dict[str, Any]:
    """Only user changes are persisted; module registrations come from manifests."""
    return {"version": CONFIG_VERSION}


def _read_toml(path: Path, fallback: dict[str, Any]) -> dict[str, Any]:
    try:
        value = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return fallback
    except tomllib.TOMLDecodeError as exc:
        line = getattr(exc, "lineno", None)
        column = getattr(exc, "colno", None)
        location = f" at line {line}, column {column}" if line and column else ""
        _CONFIG_ERRORS[path] = f"Invalid TOML{location}: {exc}"
        return _CONFIG_CACHE.get(path, fallback)
    except OSError as exc:
        _CONFIG_ERRORS[path] = str(exc)
        return _CONFIG_CACHE.get(path, fallback)
    if not isinstance(value, dict):
        _CONFIG_ERRORS[path] = "The TOML document must be a table."
        return _CONFIG_CACHE.get(path, fallback)
    expected = ("models", "defaults") if path == models_path() else ("tools", "routes", "processor_settings", "processor_models", "intake", "processor_startup", "processing_flows", "processing_flow_tests")
    invalid = next((name for name in expected if name in value and not isinstance(value[name], dict)), None)
    if invalid:
        _CONFIG_ERRORS[path] = f"The [{invalid}] section must be a TOML table."
        return _CONFIG_CACHE.get(path, fallback)
    _CONFIG_CACHE[path] = value
    _CONFIG_ERRORS.pop(path, None)
    return value


def _atomic_toml(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.stem}-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(tomli_w.dumps(value))
        if os.name != "nt":
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        _CONFIG_CACHE[path] = value
        _CONFIG_ERRORS.pop(path, None)
    finally:
        Path(temporary).unlink(missing_ok=True)


def save_models_config(value: dict[str, Any]) -> None:
    _atomic_toml(models_path(), value)


def save_tools_config(value: dict[str, Any]) -> None:
    path = processors_path()
    existing = path if path.exists() else config_directory() / "tools.toml"
    if existing.exists():
        _read_toml(existing, {})
        if existing in _CONFIG_ERRORS:
            raise ValueError(f"Cannot save {path.name}: fix the existing configuration error first: {_CONFIG_ERRORS[existing]}")
    _atomic_toml(processors_path(), value)


def _read_legacy_yaml(name: str) -> dict[str, Any] | None:
    directories = [config_directory()]
    previous = os.getenv("OSII_LEGACY_CONFIG_DIR", "").strip()
    if previous:
        directories.append(Path(previous).expanduser())
    for directory in directories:
        path = directory / name
        try:
            value = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(value, dict):
            return _drop_nulls(value)
    return None


def _drop_nulls(value: Any) -> Any:
    """TOML has no null value; omit unset fields from older YAML profiles."""
    if isinstance(value, dict):
        return {key: _drop_nulls(item) for key, item in value.items() if item is not None}
    if isinstance(value, list):
        return [_drop_nulls(item) for item in value if item is not None]
    return value


def _identifier(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")
    return normalized or "model"


def _migrate_legacy_models(osii_root: Path) -> dict[str, Any] | None:
    legacy = osii_root / "state" / "model_providers.json"
    try:
        import json

        records = json.loads(legacy.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(records, list):
        return None
    result: dict[str, Any] = {
        "version": CONFIG_VERSION,
        "models": {},
        "defaults": {},
    }
    models = result["models"]
    for record in records:
        if not isinstance(record, dict) or not record.get("enabled", True):
            continue
        base_id = _identifier(str(record.get("id") or record.get("type") or "model"))
        provider_type = "ollama-local" if record.get("type") == "ollama" else "openai-compatible"
        common = {
            "type": provider_type,
            "base_url": str(record.get("base_url") or "").rstrip("/"),
            "api_key_env": str(record.get("credential_env") or "OPENAI_API_KEY"),
            "enabled": True,
        }
        embedding = str(record.get("embedding_model") or "").strip()
        if embedding:
            alias = "minilm" if provider_type == "ollama-local" and embedding == DEFAULT_MINILM else f"{base_id}-embedding"
            models[alias] = {**common, "model": embedding, "capabilities": ["embedding"]}
            result["defaults"]["embedding"] = alias
        language = str(record.get("chat_model") or record.get("synthesis_model") or "").strip()
        if language:
            alias = "base" if provider_type == "ollama-local" and language == DEFAULT_LANGUAGE_MODEL else f"{base_id}-language"
            models[alias] = {**common, "model": language, "capabilities": ["chat", "synthesis"]}
            result["defaults"].update({"chat": alias, "synthesis": alias})
    return result


def load_models_config(osii_root: Path | None = None) -> dict[str, Any]:
    path = models_path()
    if path.exists():
        return _read_toml(path, default_models_config())
    migrated = _read_legacy_yaml("models.yml")
    if migrated is None and osii_root:
        migrated = _migrate_legacy_models(osii_root)
    value = migrated or default_models_config()
    try:
        save_models_config(value)
    except OSError:
        pass
    return value


def _migrate_legacy_tools(osii_root: Path, value: dict[str, Any]) -> dict[str, Any]:
    legacy = osii_root / "state" / "processor_endpoints.json"
    try:
        import json

        records = json.loads(legacy.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return value
    tools = value.setdefault("tools", {})
    known_endpoints = {
        str(item.get("runtime", {}).get("endpoint"))
        for item in [*builtin_tools_config()["tools"].values(), *tools.values()]
        if isinstance(item, dict)
    }
    for record in records if isinstance(records, list) else []:
        if not isinstance(record, dict):
            continue
        endpoint = str(record.get("base_url") or "").rstrip("/")
        if not endpoint or endpoint in known_endpoints:
            continue
        identifier = _identifier(str(record.get("id") or record.get("display_name") or "processor"))
        tools[identifier] = {
            "enabled": bool(record.get("enabled", True)),
            "processor_id": str(record.get("id") or identifier),
            "display_name": str(record.get("display_name") or identifier),
            "kind": str(record.get("kind") or "enricher"),
            "runtime": {"mode": "external", "endpoint": endpoint},
            "model_access": {"mode": "none"},
        }
    return value


def _migrate_core_routes(value: dict[str, Any]) -> dict[str, Any]:
    """Copy previously edited route files once; shipped native defaults stay in code."""
    core_config = Path(__file__).resolve().parents[1] / "config"
    candidates = {
        "extractor": Path(os.getenv("OSII_EXTRACTOR_ROUTES_PATH", "").strip())
        if os.getenv("OSII_EXTRACTOR_ROUTES_PATH", "").strip()
        else core_config / "extractor_routes.toml",
        "object_synthesis": core_config / "object_synth_routes.toml",
        "folder_synthesis": core_config / "folder_synth_routes.toml",
    }
    for kind, path in candidates.items():
        if kind in value.get("routes", {}):
            continue
        try:
            routes = tomllib.loads(path.read_text(encoding="utf-8")).get("routes", [])
        except (OSError, tomllib.TOMLDecodeError):
            continue
        if kind == "extractor" and path == core_config / "extractor_routes.toml" and routes == [
            {"name": "pdf-local-tika", "extractor": "tika", "fallbacks": ["local.native-text"], "extensions": [".pdf"]},
            {"name": "office-local-tika", "extractor": "tika", "fallbacks": ["local.native-text"], "extensions": [".docx", ".doc"]},
            {"name": "tika-catchall", "extractor": "tika", "fallbacks": ["local.native-text"], "extensions": ["*"]},
        ]:
            continue
        if isinstance(routes, list) and routes:
            value.setdefault("routes", {})[kind] = routes
    return value


def _migrate_legacy_settings(osii_root: Path, value: dict[str, Any]) -> dict[str, Any]:
    path = osii_root / "state" / "processor_settings.json"
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return value
    if isinstance(settings, dict):
        for name, overrides in settings.items():
            if isinstance(overrides, dict) and overrides:
                try:
                    tomli_w.dumps({"settings": overrides})
                except (TypeError, ValueError):
                    continue  # Old JSON remains readable for non-TOML values such as null.
                value.setdefault("processor_settings", {}).setdefault(name, overrides)
    return value


def load_tools_config(osii_root: Path | None = None) -> dict[str, Any]:
    path = processors_path()
    # Migrate valid legacy settings atomically, retaining all unknown fields.
    legacy = config_directory() / "tools.toml"
    if not path.exists() and legacy.exists():
        value = _read_toml(legacy, default_tools_config())
        if legacy in _CONFIG_ERRORS:
            _CONFIG_ERRORS[path] = _CONFIG_ERRORS[legacy]
            return value
        try:
            save_tools_config(value)
            legacy.unlink()
        except OSError as exc:
            _CONFIG_ERRORS[path] = f"Could not copy legacy configuration to {path.name}: {exc}"
            return value
    if path.exists():
        value = _read_toml(path, default_tools_config())
        if path in _CONFIG_ERRORS:
            return value
        if osii_root and not value.get("legacy_state_imported") and any(
            (osii_root / "state" / name).exists()
            for name in ("processor_endpoints.json", "processor_settings.json")
        ):
            value = _migrate_legacy_settings(osii_root, _migrate_legacy_tools(osii_root, value))
            value["legacy_state_imported"] = True
            try:
                save_tools_config(value)
            except OSError:
                pass
        return value
    value = _read_legacy_yaml("tools.yml") or default_tools_config()
    if "profiles" in value:
        profiles = value.pop("profiles")
        selected = profiles.get(active_profile(), profiles.get(DEFAULT_PROFILE, {})) if isinstance(profiles, dict) else {}
        value["tools"] = selected.get("tools", {}) if isinstance(selected, dict) else {}
    value = _migrate_core_routes(value)
    if osii_root:
        value = _migrate_legacy_tools(osii_root, value)
        value = _migrate_legacy_settings(osii_root, value)
        if any((osii_root / "state" / name).exists() for name in ("processor_endpoints.json", "processor_settings.json")):
            value["legacy_state_imported"] = True
    try:
        save_tools_config(value)
    except OSError:
        pass
    return value


def configured_models(osii_root: Path | None = None) -> dict[str, dict[str, Any]]:
    value = load_models_config(osii_root).get("models", {})
    return value if isinstance(value, dict) else {}


def model_connection(alias: str, osii_root: Path | None = None) -> dict[str, Any] | None:
    value = configured_models(osii_root).get(alias)
    return value if isinstance(value, dict) and value.get("enabled", True) else None


def configured_tools(osii_root: Path | None = None, profile: str | None = None) -> dict[str, dict[str, Any]]:
    overrides = load_tools_config(osii_root).get("tools", {})
    # Desktop profile IDs identify libraries. Their bridge still ships with Core.
    use_builtins = (profile or active_profile()) == DEFAULT_PROFILE or os.getenv("OSII_STANDALONE") == "1"
    tools = dict(builtin_tools_config()["tools"]) if use_builtins else {}
    if isinstance(overrides, dict):
        tools.update({key: {**tools.get(key, {}), **value} if isinstance(value, dict) else value for key, value in overrides.items()})
    # Keep archived registrations on disk for restoration, but omit them from
    # active Setup/discovery. Historical extraction bundles are untouched.
    tools = {key: value for key, value in tools.items()
             if key not in ARCHIVED_EXTRACTOR_IDS
             and (not isinstance(value, dict) or value.get("processor_id") not in ARCHIVED_EXTRACTOR_IDS)}
    # An explicit deployment opt-out also suppresses a saved registration with
    # the same ID; do not erase the saved choices or their provenance.
    from osii.processor_modules import discover_processors
    for processor in discover_processors():
        if not processor.is_enabled(os.environ):
            tools.pop(processor.registration_id, None)
    return tools


def tool_for_processor(processor_id: str, osii_root: Path | None = None) -> tuple[str, dict[str, Any]] | None:
    for tool_id, tool in configured_tools(osii_root).items():
        if not isinstance(tool, dict) or not tool.get("enabled", True):
            continue
        identities = {str(tool.get("processor_id") or ""), *map(str, tool.get("aliases") or [])}
        if processor_id in identities:
            return tool_id, tool
    return None


def configuration_status() -> dict[str, Any]:
    """Return paths and parse failures without exposing any secret values."""
    secret_file = os.getenv("OSII_ENV_FILE", "").strip()
    files = {
        "models": models_path(), "processors": processors_path(),
        "secrets": Path(secret_file).expanduser().resolve() if secret_file else secrets_path(),
    }
    return {
        "directory": str(config_directory()),
        "active_profile": active_profile(),
        "files": {name: str(path) for name, path in files.items()},
        "errors": {
            name: _CONFIG_ERRORS[path]
            for name, path in files.items()
            if path in _CONFIG_ERRORS
        },
        "generation": max(
            (path.stat().st_mtime_ns for path in files.values() if path.exists()),
            default=0,
        ),
    }


def processor_model_access(processor_id: str, osii_root: Path | None = None) -> dict:
    """Registered processors keep their existing settings. Discovery-only services have no registration."""
    configured = tool_for_processor(processor_id, osii_root)
    if configured:
        return configured[1].get("model_access") or {}
    return {"bindings": load_tools_config(osii_root).get("processor_models", {}).get(processor_id, {})}


def model_choice(processor_id: str, capability: str, configuration: dict, bindings: dict,
                 *, protocol: str = "") -> dict:
    """Resolve both a runtime alias and the compatible choices shown in Services."""
    models = configuration.get("models", {})
    choices = [
        name for name, record in models.items()
        if isinstance(record, dict) and record.get("enabled", True) and record.get("model", name)
        and capability in record.get("capabilities", [])
        and (not protocol or record.get("type") == protocol)
    ]
    selected = str(bindings.get(capability) or "")
    # Legacy wiki presets were shipped even in profiles without these aliases.
    legacy = {"toolbox.readable-wiki": "top", "toolbox.concept-entity-wiki": "mid"}
    if selected == legacy.get(processor_id) and selected not in models:
        selected = ""
    default = configuration.get("defaults", {}).get(capability)
    # Provider-specific adapters have their own startup fallback. Never send the
    # default for a different protocol to the adapter's endpoint.
    inherited = default if default in choices else (choices[0] if choices and not protocol else "")
    active = selected or inherited
    return {"selected": selected, "inherited": inherited, "active": active if active in choices else "",
            "choices": choices, "default": default if default in choices else ""}


def resolve_tool_models(processor_id: str, requirements: dict[str, str], osii_root: Path,
                        overrides: dict[str, str] | None = None) -> dict[str, str]:
    """Use run choices first, then processor overrides, then the current profile defaults."""
    if not requirements:
        return {}
    access = processor_model_access(processor_id, osii_root)
    if access.get("mode", "gateway") == "none":
        if "required" in requirements.values():
            raise ValueError("This tool needs a model. Choose one in Intake & Setup.")
        return {}
    bindings = {**(access.get("bindings") or {}), **(overrides or {})}
    configuration = load_models_config(osii_root)
    result = {}
    for capability, requirement in requirements.items():
        choice = model_choice(processor_id, capability, configuration, bindings)
        if not choice["active"]:
            if requirement == "required" or choice["selected"]:
                raise ValueError(f"Choose an enabled {capability} model for this tool in Intake & Setup.")
            continue
        result[capability] = choice["active"]
    return result


# Compatibility for integrations importing the old path helper.
tools_path = processors_path
