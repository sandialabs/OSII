"""Named, snapshot-able processing choices shared by Setup and durable jobs."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json
import os
import sys
from osii.configuration import load_tools_config, load_models_config
from osii.domain.processing.extractor_selection import (
    IMAGE_OCR_EXTENSIONS, NATIVE_EXTENSIONS, active_extractor_routes,
    default_extractor_routes, load_extractor_routes,
)
from osii.domain.processing.defaults import configured_intake_defaults
from osii.domain.processing.processor_actions import builtin_enrichers, enricher_details
from osii.domain.model_provider_config import selected_processor


SAMPLE_ROOT = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[4]
TEXT_LAYER_SAMPLE = SAMPLE_ROOT / "scripts/demo-data/nist-cloud-computing.pdf"
TEXT_LAYER_SAMPLE_PAGE = 5  # physical PDF page 6: the definition, not its cover
TEXT_LAYER_SAMPLE_ID = "nist-cloud-definition"
OFFLINE_FLOW_ID = "standalone-offline"
SEMANTIC_FLOW_ID = "standalone-semantic"
LEGACY_FLOW_ID = "standalone-legacy"
FORCE_OCR_FLOW_ID = "standalone-force-ocr"


def default_processing_flow_id():
    if os.getenv("OSII_STANDALONE") == "1":
        return SEMANTIC_FLOW_ID if os.getenv("OSII_DEFAULT_EMBEDDER") else OFFLINE_FLOW_ID
    return "bundled"


def processing_flows(root):
    defaults = configured_intake_defaults()
    common = {"synthesizer_name": defaults.get("synthesizer") or selected_processor("synthesizer", osii_root=root),
              "enricher_name": defaults.get("enricher") or "local.stats-keywords",
              "chunk_size": defaults["chunk_size"], "chunk_overlap": defaults["chunk_overlap"]}
    bundled = default_extractor_routes()
    native = "local.native-text"
    tesseract = "local.tesseract-page-ocr"
    banyan = "banyan.nemotron-parse"
    documents = {"name": "documents", "extensions": [ext for ext in NATIVE_EXTENSIONS if ext != ".pdf"], "extractor": native}
    values = {
        "bundled": {"name": "Basic", "description": "Read text from PDFs, Office documents, and text files.",
                    "routes": [{"name": "native-text", "extensions": NATIVE_EXTENSIONS, "extractor": native}], **common},
        "intermediate": {"name": "Intermediate", "description": "Keep PDF text and use Tesseract for scanned pages and images.",
                         "routes": bundled[:-1], **common},
        "advanced-ocr": {"name": "Advanced", "description": "Use Banyan’s Nemotron vision model to read PDF pages and images.",
                         "routes": [
                             {"name": "pdf-ocr", "extensions": [".pdf"], "extractor": banyan, "fallbacks": [native, tesseract]},
                             {"name": "image-ocr", "extensions": IMAGE_OCR_EXTENSIONS, "extractor": banyan, "fallbacks": [tesseract]},
                             documents,
                         ], **common},
    }
    configured = load_extractor_routes()
    if configured != bundled:
        values["configured"] = {"name": "Saved extraction routing", "routes": configured, **common}
    settings = load_tools_config()
    for identifier, value in settings.get("processing_flows", {}).items():
        previous = values.get(identifier, {})
        values[identifier] = {**common, **previous, **value, "routes": active_extractor_routes(value.get("routes", bundled))}
        if (identifier, value.get("name")) in {("bundled", "Default bundled processes"), ("advanced-ocr", "Advanced OCR")}:
            values[identifier]["name"] = previous["name"]
    default_flow = default_processing_flow_id()
    if default_flow in {OFFLINE_FLOW_ID, SEMANTIC_FLOW_ID}:
        values[OFFLINE_FLOW_ID] = {
            **common,
            "name": "Text and keywords (offline)",
            "routes": bundled[:-1],
            "synthesizer_name": "local.extractive-preview",
            "enricher_name": "local.stats-keywords",
            "build_embeddings": False,
            "editable": False,
        }
        values[LEGACY_FLOW_ID] = {
            **values[OFFLINE_FLOW_ID],
            "name": "Legacy documents · OCR scans",
            "description": "Keep native PDF text and use OCR on scanned pages. Build keyword search.",
        }
        values[FORCE_OCR_FLOW_ID] = {
            **values[LEGACY_FLOW_ID],
            "name": "Legacy documents · Force OCR",
            "description": "Reprocess the selection and run OCR on every PDF page and supported image.",
            "routes": [
                {"name": "legacy-pdf", "extractor": tesseract, "fallbacks": [], "extensions": [".pdf"]},
                *bundled[1:-1],
            ],
            "extractor_settings": {tesseract: {"preserve_pdf_text": False}},
        }
    if default_flow == SEMANTIC_FLOW_ID:
        values[SEMANTIC_FLOW_ID] = {
            **values[OFFLINE_FLOW_ID],
            "name": "Text, keywords and semantic search",
            "build_embeddings": True,
        }
    try:
        sample_hash = sha256(TEXT_LAYER_SAMPLE.read_bytes()).hexdigest()
    except OSError:
        sample_hash = "missing"
    result = []
    builtins = builtin_enrichers()
    for identifier, value in values.items():
        fingerprint = sha256(json.dumps({"sample": [TEXT_LAYER_SAMPLE_ID, sample_hash, TEXT_LAYER_SAMPLE_PAGE], "flow": value, "models": load_models_config(root),
            "settings": settings.get("processor_settings", {}), "startup": settings.get("processor_startup", {}),
            **({"processor_models": settings["processor_models"]} if settings.get("processor_models") else {}),
            "processors": settings.get("tools", {})}, sort_keys=True).encode()).hexdigest()
        report = settings.get("processing_flow_tests", {}).get(identifier)
        if not report or report.get("fingerprint") != fingerprint:
            report = None
        flow = {"id": identifier, "run_synthesis": True, "run_enrichment": True, "build_embeddings": True,
                **deepcopy(value), "fingerprint": fingerprint, "test": report}
        descriptor = builtins.get(flow["enricher_name"])
        if descriptor:
            flow.update(enricher_details(descriptor))
        for step in (report or {}).get("results", []):
            if step.get("step") == "enrich" and step.get("processor") == flow["enricher_name"] and step.get("operation"):
                flow.update(enricher_operation=step["operation"], enricher_action=step.get("action"))
                break
        result.append(flow)
    return result


def get_flow(root, identifier):
    return next((flow for flow in processing_flows(root) if flow["id"] == identifier), None)


def flow_payload(flow):
    from osii.domain.processing.quick_intake import SIMPLE_FLOWS
    simple = {"workflow": "intake", "extract_mode": "missing", "extractor_overrides": {},
              "extraction_policy": "auto", "include_subfolders": False} if flow["id"] in SIMPLE_FLOWS else {}
    if flow["id"] == FORCE_OCR_FLOW_ID:
        simple["extract_mode"] = "reprocess"
    return {**simple, "run_extraction": True,
            "synthesizer_name": flow["synthesizer_name"] if flow.get("run_synthesis", True) else None,
            "enricher_name": flow["enricher_name"] if flow.get("run_enrichment", True) else None,
            "build_embeddings": flow.get("build_embeddings", True),
            "chunk_size": flow["chunk_size"], "chunk_overlap": flow["chunk_overlap"],
            "processing_flow": deepcopy(flow)}


def resolve_requested_flow(root: Path, identifier: str) -> dict | None:
    from osii.domain.processing.quick_intake import SIMPLE_FLOWS, flow
    if identifier in SIMPLE_FLOWS:
        return flow(root, identifier)
    return get_flow(root, identifier)
