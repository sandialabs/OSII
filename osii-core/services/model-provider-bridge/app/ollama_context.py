"""Keep Ollama from silently dropping evidence from a document prompt."""

from collections.abc import Callable
import re

import requests


MAX_RETRY_CONTEXT = 65_536
CONTEXT_INCREMENT = 4_096
_CONTEXT_ERROR = re.compile(
    r"request \((\d+) tokens\) exceeds the available context size \((\d+) tokens\)"
)


class OllamaContextOverflow(ValueError):
    def __init__(self, prompt_tokens: int, context_tokens: int) -> None:
        self.prompt_tokens = prompt_tokens
        self.context_tokens = context_tokens
        super().__init__(
            f"Ollama needs to read {prompt_tokens:,} input tokens, but the available "
            f"context is {context_tokens:,} tokens. Use a smaller synthesis window "
            "or wiki input batch, or select a model with a larger context."
        )


def raise_for_context_overflow(response: requests.Response) -> None:
    # Ollama rejects the oversized prompt before generation when truncate=false.
    # Only retry that explicit error, never an unrelated provider failure.
    if response.status_code == 400:
        match = _CONTEXT_ERROR.search(response.text)
        if match:
            raise OllamaContextOverflow(int(match[1]), int(match[2]))


def complete_document_chat(send: Callable[[dict], dict], payload: dict) -> dict:
    # Keep the provider's configured context for requests that already fit.
    request = {**payload, "truncate": False, "shift": False}
    try:
        return send(request)
    except OllamaContextOverflow as overflow:
        options = request["options"]
        needed = max(
            overflow.prompt_tokens + max(0, options["num_predict"]),
            overflow.context_tokens + 1,
        )
        retry_context = (
            (needed + CONTEXT_INCREMENT - 1) // CONTEXT_INCREMENT * CONTEXT_INCREMENT
        )
        if retry_context > MAX_RETRY_CONTEXT:
            raise
        return send({**request, "options": {**options, "num_ctx": retry_context}})
