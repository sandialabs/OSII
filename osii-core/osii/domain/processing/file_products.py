"""Read file products for eligibility and compact, persistent before/after comparisons."""

import json
import tomllib
from pathlib import Path

from osii.domain.artifacts.artifact_staleness import get_artifact_staleness
from osii.domain.artifacts.enrichment_artifacts import _variant_basename
from osii.domain.artifacts.products import read_product
from osii.domain.document_metadata import METADATA_ENRICHER, generated_metadata_product, read_manual_metadata_product
from osii.domain.processing.extractor_selection import require_source_type
from osii.domain.processing.file_methods import digest
from osii.domain.storage.filesystem import filesystem_path


def _stamp(path):
    try:
        info = path.stat()
        return info.st_size, info.st_mtime_ns
    except FileNotFoundError:
        return None


def _output(obj, spec):
    if spec["kind"] == "synthesizer":
        return obj / "synth.txt"
    name = _variant_basename(spec["output"], spec["method"])
    return obj / "enrichments" / (name + ".json")


def excerpt(text):
    return text[:1800] + ("…" if len(text) > 1800 else "")


def summarize(data):
    if not data:
        return ""
    if not isinstance(data, dict):
        return excerpt(str(data))
    if data.get("text") or data.get("markdown"):
        return excerpt(str(data.get("text") or data.get("markdown")))
    rows = data.get("rows", [])
    examples = []
    for row in rows[:8]:
        if isinstance(row, dict):
            if "field" in row:
                if row.get("value"):
                    examples.append(f'{row["field"]} — {row["value"]}')
            elif "keywords" in row:
                examples.append(", ".join(map(str, row["keywords"][:10])))
            elif "topic" in row:
                examples.append(f'{row["topic"]} — {row.get("evidence", "")}')
            else:
                examples.append(" · ".join(str(v) for v in row.values() if v is not None))
    if examples and len(rows) > 8:
        examples.append("…")
    return excerpt("\n".join(examples) or json.dumps(data, ensure_ascii=False))


def preview(root, fid, spec, variant=None):
    obj = filesystem_path(root / "objects" / fid)
    if spec["kind"] == "extractor":
        if variant:
            from osii.domain.artifacts.extraction_variants import read_extraction_text
            return excerpt(read_extraction_text(root, fid, variant)["text"])
        from osii.domain.artifacts.text_representations import get_preferred_text_representation
        return excerpt((get_preferred_text_representation(root, fid) or {}).get("text", ""))
    path = _output(obj, spec)
    if spec["output"] == "topics" and not path.exists():
        keywords = obj / "enrichments" / "table--local.stats-keywords.json"
        if keywords.exists():
            return summarize(read_product(root, keywords)["data"])
        for path in sorted((obj / "enrichments").glob("keywords--*.json")):
            if not path.name.endswith(".meta.json"):
                return summarize(read_product(root, path)["data"])
        return ""
    if spec["method"] == METADATA_ENRICHER:
        from osii.domain.read.synthesis import get_suggested_metadata
        fields = get_suggested_metadata(root, fid).get("document_metadata") or {}
        if fields:
            return summarize({"rows": [{"field": key, "value": value.get("value")}
                                       for key, value in fields.items() if isinstance(value, dict)]})
    return summarize(read_product(root, path)["data"])


def inspect_file(root, fid, path, spec, capabilities):
    """Review local records only. No reading originals or creating legacy extraction versions."""
    obj = filesystem_path(root / "objects" / fid)
    if not obj.is_dir() or not obj.resolve().is_relative_to(filesystem_path(root / "objects").resolve()):
        return {"state": "unavailable"}
    index_path = obj / "extractions" / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.is_file() else {}
    primary = index.get("primary_id")
    text = _stamp(obj / "text.txt")
    edited = _stamp(obj / "edited_text.json")
    input_key = digest([text, edited, _stamp(obj / "expert-context.md")])
    if spec["kind"] == "extractor":
        try:
            require_source_type(Path(path), capabilities, spec["method"])
        except ValueError:
            return {"state": "unsupported"}
        matches = [v for v in index.get("variants", []) if v["extractor"]["name"] == spec["method"]
                   and v.get("status") == "done"]
        state = "missing"
        if matches:
            variant = matches[-1]["id"]
            if "/" in variant or "\\" in variant or variant in {"", ".", ".."}:
                return {"state": "unavailable"}
            config = obj / "extractions" / variant / "provenance.toml"
            saved = tomllib.loads(config.read_text(encoding="utf-8")).get("config", {}) if config.exists() else {}
            state = "current" if saved.get("processing_method") == spec["fingerprint"] else "different"
        elif not primary and text and (obj / "provenance.toml").exists():
            current = tomllib.loads((obj / "provenance.toml").read_text(encoding="utf-8"))
            if current.get("extractor", {}).get("name") == spec["method"]:
                state = "different"
        before = next((v["extractor"]["name"] for v in index.get("variants", []) if v["id"] == primary), None)
        return {"state": state, "previous": before,
                "stamp": digest([primary, matches, input_key])}
    if not (text and text[0] or edited):
        return {"state": "no_text"}
    extra = {}
    if spec["method"] == METADATA_ENRICHER:
        revision, manual = read_manual_metadata_product(root, fid)
        if revision:
            if not generated_metadata_product(manual):
                return {"state": "protected"}
            extra["supersedes_generated_metadata"] = revision
    target = _output(obj, spec)
    state = "missing"
    previous = None
    stamp = None
    if not target.exists() and spec["method"] == METADATA_ENRICHER:
        from osii.domain.read.synthesis import get_suggested_metadata
        legacy = get_suggested_metadata(root, fid)
        if legacy.get("document_metadata"):
            previous = legacy.get("metadata_model") or legacy.get("metadata_processor") or "Earlier suggestions"
            stamp = digest(legacy)
            state = "different"
    if target.exists():
        product = read_product(root, target)
        stamp = product["current"]
        active = next((r for r in product["revisions"] if r["id"] == stamp), {})
        if active.get("origin") == "human":
            return {"state": "protected"}
        prov = active.get("provenance") or {}
        models = prov.get("models") or {}
        chat = models.get("chat") or {}
        previous = (chat.get("model") or chat.get("alias") if isinstance(chat, dict) else chat) or prov.get("tool")
        if spec["kind"] == "synthesizer" and not previous:
            path = obj / "provenance.toml"
            if path.exists():
                record = tomllib.loads(path.read_text(encoding="utf-8")).get("synthesis", {})
                previous = record.get("config", {}).get("model") or record.get("name")
        previous = previous or "Previous result"
        stale = (get_artifact_staleness(root, fid) or {}).get("stale", {})
        flag = "syntheses" if spec["kind"] == "synthesizer" else "enrichments"
        if spec["method"] == METADATA_ENRICHER:
            flag = "document_metadata"
        if (stale.get(flag) or (prov.get("processing_input") and prov["processing_input"] != input_key)
                or (prov.get("input_extraction_id") and prov["input_extraction_id"] !=
                    ("edited" if edited else primary or "canonical"))):
            state = "stale"
        elif prov.get("processing_method") == spec["fingerprint"]:
            state = "current"
        else:
            state = "different"
    return {"state": state, "stamp": digest([input_key, primary, stamp, extra]), "previous": previous,
            "extra": {**extra, "processing_input": input_key}}


def inspect_safely(root, fid, path, spec, capabilities):
    try:
        return inspect_file(root, fid, path, spec, capabilities)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {"state": "unavailable"}
