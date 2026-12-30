"""Use the existing single-connection gateway with an explicit destination check."""

import json
import os
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import ValidationError
import requests

from osii.configuration import load_models_config, model_connection
from osii.model_gateway_tokens import connection_fingerprint, gateway_destination, issue_model_gateway_token


class ModelFailure(RuntimeError):
    pass


class InvalidReply(ModelFailure):
    """A structurally invalid answer may be retried with explicit format guidance."""


def destination(root, alias):
    config = model_connection(alias, root)
    if not config or "chat" not in config.get("capabilities", []) or not config.get("model"):
        return None
    config = gateway_destination(config)
    try:
        url = urlsplit(config.get("base_url") or "")
    except ValueError:
        return None
    if not url.hostname or url.username is not None or url.password is not None or url.scheme not in ("http", "https"):
        return None
    ollama = config.get("type") == "ollama-local"
    return {
        "alias": alias, "name": config.get("display_name") or url.hostname,
        "model": config["model"], "host": url.netloc, "fingerprint": connection_fingerprint(config),
        "remote": not (ollama and url.hostname in {"127.0.0.1", "localhost", "::1"}),
        "ollama": ollama,
    }


def connections(root):
    config = load_models_config(root)
    default = config.get("defaults", {}).get("chat")
    aliases = sorted(config.get("models", {}), key=lambda alias: alias != default)
    return [item for alias in aliases if (item := destination(root, alias))]


def complete(root, target, instruction, data, schema):
    """One JSON-only reply. Neither generated code nor tool calls reach the browser."""
    if target != destination(root, target["alias"]):
        raise ModelFailure("The connection changed. Choose the model again.")
    token = issue_model_gateway_token(
        tool_id="document-qa", job_id=uuid4().hex, bindings={"chat": target["alias"]},
        connection_fingerprints={"chat": target["fingerprint"]}, max_requests=1, bind_destination=True,
    )
    output = schema.model_json_schema()
    format_spec = ({"type": "json_schema", "json_schema": {"name": schema.__name__, "schema": output}}
                   if target["ollama"] else {"type": "json_object"})
    payload = {
        "model": target["alias"], "temperature": 0, "max_tokens": 1400, "response_format": format_spec,
        "messages": [
            {"role": "system", "content": instruction + "\nReturn only a JSON object matching " + json.dumps(output)},
            {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
        ],
    }
    url = os.getenv("OSII_MODEL_GATEWAY_PUBLIC_URL", "http://127.0.0.1:8095/v1").rstrip("/")
    try:
        result = requests.post(url + "/chat/completions", json=payload, timeout=(5, 100),
                               allow_redirects=False, headers={"Authorization": "Bearer " + token})
        if not result.ok or result.is_redirect:
            raise ModelFailure(f"Chat request failed (HTTP {result.status_code}). Check this model in Services.")
        choice = result.json()["choices"][0]
        if choice.get("finish_reason") == "length":
            raise ModelFailure("The model reached its output limit. Ask a narrower question.")
        content = choice["message"]["content"]
        if not isinstance(content, str) or len(content) > 24000:
            raise ValueError
        return schema.model_validate_json(content.strip().removeprefix("```json").removesuffix("```").strip())
    except requests.RequestException:
        raise ModelFailure("The model gateway did not respond. Check Services and retry.") from None
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        field = ".".join(str(k) for k in error["loc"] if k in schema.model_fields or isinstance(k, int))
        raise InvalidReply(f"Invalid {schema.__name__} reply ({field or 'response'}: {error['type']}).") from None
    except (KeyError, IndexError, TypeError, ValueError):
        raise ModelFailure("The model returned an invalid response. Try a more specific question or another model.") from None
