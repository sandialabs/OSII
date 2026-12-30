"""Expose model choices without handing endpoint credentials to the dashboard."""

from pathlib import Path
from urllib.parse import urlsplit

from osii.configuration import (
    configured_tools, load_models_config, load_tools_config, model_choice,
    save_tools_config, tool_for_processor,
)
from osii.domain.model_provider_config import ADAPTERS, adapter_choice, processor_model


def processor_models(root: Path, readiness: dict) -> dict:
    config = load_models_config(root)
    options = {}
    for alias, record in config.get("models", {}).items():
        if not isinstance(record, dict) or not record.get("enabled", True) or not record.get("model", alias):
            continue
        try:
            host = urlsplit(record.get("base_url") or "").hostname
        except ValueError:
            host = None
        provider = record.get("display_name") or ("Ollama" if record.get("type") == "ollama-local" else host)
        options[alias] = {"model": record.get("model", alias), "provider": provider or alias}

    discovered = load_tools_config(root).get("processor_models", {})
    registrations = {tool.get("processor_id"): tool for tool in configured_tools(root).values()
                     if isinstance(tool, dict) and tool.get("enabled", True)}
    requirements = {name: tool.get("model_requirements", {}) for name, tool in registrations.items()}
    assignments = {}
    for group in ("extractors", "synthesizers", "embedders", "enrichers"):
        for item in readiness.get(group, []):
            name = item["id"]
            if name in ADAPTERS:
                role, _ = ADAPTERS[name]
                choice = adapter_choice(name, config)
                if not choice["inherited"] and not choice["selected"]:
                    choice["startup"] = processor_model(name, group[:-1], osii_root=root)
                assignments[name] = {role: choice}
            else:
                roles = (item.get("descriptor") or {}).get("model_requirements")
                if roles:
                    requirements[name] = roles

    for name, roles in requirements.items():
        if not name or not roles or name in ADAPTERS:
            continue
        access = registrations.get(name, {}).get("model_access") or {}
        saved = access.get("bindings", {}) if name in registrations else discovered.get(name, {})
        assignments[name] = {}
        for role, requirement in roles.items():
            choice = model_choice(name, role, config, saved)
            if access.get("mode") == "none":
                choice.update(active="", disabled=True)
            assignments[name][role] = {**choice, "optional": requirement == "optional"}
    return {"options": options, "assignments": assignments}


def save_bindings(root: Path, name: str, requirements: dict, bindings: dict[str, str]) -> None:
    """Change only model access. Resetting a role removes its pin, even when offline."""
    config = load_models_config(root)
    adapter = ADAPTERS.get(name)
    if adapter:
        requirements = {adapter[0]: "required"}
    if not requirements or not bindings or not bindings.keys() <= requirements.keys():
        raise ValueError("Choose a model role supported by this processor.")
    protocol = adapter[1] if adapter else ""
    for role, alias in bindings.items():
        if alias and alias not in model_choice(name, role, config, {}, protocol=protocol)["choices"]:
            raise ValueError(f"Choose an enabled, compatible {role} model.")

    registration = None if adapter else tool_for_processor(name, root)
    settings = load_tools_config(root)
    if registration:
        key, tool = registration
        current = (tool.get("model_access") or {}).get("bindings", {})
    else:
        current = settings.get("processor_models", {}).get(name, {})
    updated = {role: value for role, value in {**current, **bindings}.items() if value}
    if registration:
        entry = settings.setdefault("tools", {}).setdefault(key, {})
        entry["model_access"] = {"mode": "gateway", "bindings": updated}
    elif updated:
        settings.setdefault("processor_models", {})[name] = updated
    else:
        settings.get("processor_models", {}).pop(name, None)
    save_tools_config(settings)
