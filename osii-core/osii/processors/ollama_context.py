"""Keep Ollama from silently dropping evidence from a document prompt."""

from collections.abc import Callable
import re

import requests


MAX_RETRY_CONTEXT = 65_536
CONTEXT_INCREMENT = 4_096
_CONTEXT_ERROR = re.compile(
    r"request \((\d+) tokens\) exceeds the available context size \((\d+) tokens\)"
)


class OllamaPromptIncomplete(ValueError):
    """Ollama rejected or appears to have clipped source text."""


class _UnspecifiedOverflow(OllamaPromptIncomplete):
    """The provider reported overflow without giving input and context sizes."""


class OllamaContextOverflow(OllamaPromptIncomplete):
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
        if "prompt is longer than the context length" in response.text.lower():
            raise _UnspecifiedOverflow("Ollama cannot fit the prompt. Reduce the input window or choose a larger model.")


def complete_document_chat(send: Callable[[dict], dict], payload: dict) -> dict:
    # Keep the provider's configured context for requests that already fit.
    request = {**payload, "truncate": False, "shift": False}
    try:
        result = send(request)
    except (OllamaContextOverflow, _UnspecifiedOverflow) as overflow:
        options = request["options"]
        if isinstance(overflow, OllamaContextOverflow):
            needed = max(
                overflow.prompt_tokens + max(0, options["num_predict"]),
                overflow.context_tokens + 1,
            )
        else:
            # Some releases omit token counts. Allow one bounded retry while
            # retaining truncate=False so an underestimate cannot drop pages.
            size = sum(len(str(msg.get("content", "")).encode("utf-8")) for msg in request["messages"])
            needed = max(8192, size // 2 + 512 + max(0, options["num_predict"]))
        retry_context = (
            (needed + CONTEXT_INCREMENT - 1) // CONTEXT_INCREMENT * CONTEXT_INCREMENT
        )
        if retry_context > MAX_RETRY_CONTEXT:
            raise
        result = send({**request, "options": {**options, "num_ctx": retry_context}})

    # Older Ollama versions may ignore truncate=false. Check the provider's
    # count against a conservative word count to flag severe clipping.
    evaluated = result.get("prompt_eval_count")
    words = sum(
        len(re.findall(r"\w+", message["content"]))
        for message in request["messages"]
        if isinstance(message.get("content"), str)
    )
    if (result.get("truncated") is True or result.get("done_reason") in {"truncated", "context_length"}
            or (words >= 1024 and isinstance(evaluated, int) and evaluated < 0.6 * words)):
        counts = f" It reported {evaluated:,} prompt tokens for {words:,} words." if isinstance(evaluated, int) else ""
        raise OllamaPromptIncomplete(
            "Ollama appears to have truncated the input." + counts
            + " OSII discarded the response. Reduce the input window or use a model with a larger context."
        )
    return result
