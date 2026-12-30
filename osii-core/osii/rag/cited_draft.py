"""Constrain local report generation to paragraphs with verifiable quoted evidence."""

import json
import re


def draft_schema(evidence):
    paragraph = {
        "type": "object",
        "properties": {
            "text": {"type": "string", "maxLength": 900},
            "source": {"type": "string", "enum": [item["id"] for item in evidence]},
            "quote": {"type": "string", "maxLength": 120},
        },
        "required": ["text", "source", "quote"],
    }
    return {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "paragraphs": {"type": "array", "items": paragraph, "minItems": 1, "maxItems": 10},
        },
        "required": ["title", "paragraphs"],
    }


def render_draft(response, evidence):
    # The local writer discards uncited prose and returns source notes. Never
    # create links for output that only happens to resemble a source identifier.
    fallback = "No grounded draft."

    def normalize(value):
        return " ".join(value.split()).casefold()

    try:
        parsed = json.loads(response)
    except ValueError:
        return fallback
    if not isinstance(parsed, dict) or not isinstance(parsed.get("title"), str):
        return fallback
    items = parsed.get("paragraphs")
    if not isinstance(items, list) or not 1 <= len(items) <= 10:
        return fallback
    by_id = {item["id"]: normalize(item["excerpt"]) for item in evidence}
    parts = ["# " + " ".join(parsed["title"].split())]
    for item in items:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(k), str) for k in ("quote", "text", "source")
        ):
            return fallback
        source, quote = item["source"], normalize(item["quote"])
        text = " ".join(item["text"].split())
        if len(quote) < 10 or quote not in by_id.get(source, "") or not text:
            return fallback
        if re.search(r"\[|https?://", text + parts[0]):
            return fallback
        parts.append(f"{text} [[{source}]]")
    return "\n\n".join(parts)
