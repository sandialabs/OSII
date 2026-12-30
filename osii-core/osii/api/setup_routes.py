"""Human-facing setup summary and safe proxy to the local capability supervisor."""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, HTTPException, Request
import requests

from osii.api.model_provider_routes import _load, _public, _with_runtime_defaults
from osii.domain.processing.capability_readiness import intake_capability_readiness
from osii.domain.processor_models import processor_models
from osii.configuration import configuration_status
from osii.domain.processing.source_access import source_access_summary


router = APIRouter(prefix="/api/admin", tags=["setup"])


def _supervisor_request(method: str, path: str) -> dict[str, Any]:
    base_url = os.getenv("OSII_SERVICE_SUPERVISOR_URL", "").rstrip("/")
    token = os.getenv("OSII_SERVICE_SUPERVISOR_TOKEN", "")
    if not base_url or not token:
        raise HTTPException(status_code=503, detail="Local service control is not available in this deployment")
    try:
        response = requests.request(
            method,
            f"{base_url}{path}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=185 if method == "POST" else 8,
        )
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise HTTPException(status_code=503, detail=f"Local service supervisor is unavailable: {exc}") from exc
    if not response.ok:
        raise HTTPException(status_code=response.status_code, detail=payload.get("detail", "Service action failed"))
    return payload


def _services() -> tuple[bool, list[dict[str, Any]]]:
    try:
        return True, list(_supervisor_request("GET", "/services").get("services", []))
    except HTTPException:
        return False, []


def _health_only_services(readiness: dict[str, Any]) -> list[dict[str, Any]]:
    lookup = {
        str(item.get("id")): item
        for group in ("extractors", "synthesizers", "embedders", "enrichers")
        for item in readiness.get(group, [])
    }
    definitions = (
        ("local.native-text", "Python document extractor", "Reads text-layer PDFs, Office files, and text formats."),
        ("local.tesseract-page-ocr", "Tesseract OCR — full page", "Runs ordinary Tesseract once per complete PDF or image page."),
        ("local.extractive-preview", "Source excerpt preview", "Creates a cited preview without an AI model."),
        ("local.hashing", "Lexical hashing compatibility embedder", "Optional lexical vectors; BM25 works without it."),
        ("local.stats-keywords", "Statistics and keywords enricher", "Creates local statistics and keyword artifacts."),
    )
    result = []
    for capability_id, title, description in definitions:
        item = lookup.get(capability_id)
        if item is None:
            continue
        result.append({
            "id": capability_id.split(".")[-1],
            "display_name": title,
            "description": description,
            "status": "external" if item.get("available") else "stopped",
            "ownership": "external" if item.get("available") else "none",
            "url": item.get("base_url") or "",
            "health_path": "/health",
            "can_start": False,
            "can_stop": False,
            "can_restart": False,
            "prerequisite": "Managed by this deployment." if not item.get("available") else None,
            "detail": item.get("detail"),
        })
    return result


def _selected_method(readiness: dict[str, Any], kind: str) -> dict[str, Any]:
    collection_name = f"{kind}s" if kind != "enricher" else "enrichers"
    selected = str(readiness["defaults"].get(kind) or "")
    for item in readiness.get(collection_name, []):
        aliases = item.get("aliases") or []
        if item.get("id") == selected or selected in aliases:
            if not item.get("available") and kind == "synthesizer":
                baseline = next(
                    (
                        candidate
                        for candidate in readiness.get("synthesizers", [])
                        if candidate.get("id") == "local.extractive-preview"
                        and candidate.get("available")
                    ),
                    None,
                )
                if baseline is not None:
                    item = baseline
                    selected = "local.extractive-preview"
            if not item.get("available") and kind == "embedder":
                return {
                    "id": "bm25",
                    "display_name": "Off — keyword search remains available",
                    "available": False,
                    "description": "Connect an embedding model for AI-powered search. Keyword search is always available.",
                    "model": None,
                }
            return {
                "id": selected,
                "display_name": item.get("display_name") or selected,
                "available": bool(item.get("available")),
                "description": item.get("description") or "",
                "model": item.get("model"),
            }
    labels = {
        "extractor": "Python PDF and Office text extractor",
        "synthesizer": "Source excerpt preview — no AI",
        "embedder": "Off — keyword search remains available",
        "enricher": "Statistics and keywords",
    }
    return {
        "id": selected,
        "display_name": labels[kind],
        "available": kind != "embedder",
        "description": "",
        "model": None,
    }


@router.get("/setup")
def setup_summary(request: Request, include_source: bool = True):
    osii_root = request.app.state.osii_root.resolve()
    readiness_provider=getattr(request.app.state,"intake_readiness",None)
    readiness = readiness_provider(request) if readiness_provider else intake_capability_readiness(osii_root)
    if include_source:
        readiness["source"] = source_access_summary(
            request.app.state.shared_volume_root, osii_root,
            configured_kind=getattr(request.app.state, "source_kind", "auto"),
        )
    service_control_available, services = _services()
    if not service_control_available:
        services = _health_only_services(readiness)
    records = sorted(
        _with_runtime_defaults(_load(osii_root)),
        key=lambda item: (int(item.get("priority", 100)), item.get("id", "")),
    )
    providers = [_public(item) for item in records]
    extraction_ready = any(item.get("available") for item in readiness["extractors"])
    selected = readiness["defaults"].get("embedder")
    embedding = next((item for item in readiness["embedders"]
                      if item.get("id") == selected or selected in (item.get("aliases") or [])), None)
    embedding_ready = bool(embedding and embedding.get("available") and not embedding.get("lexical") and embedding.get("id") != "local.hashing")
    ai_ready = embedding_ready and bool(readiness.get("language_model", {}).get("available"))
    if not extraction_ready:
        overall = "action_required"
        headline = "Document reading needs attention"
    elif ai_ready:
        overall = "ready"
        headline = "Ready for Intake"
    elif embedding_ready:
        overall = "ready_optional"
        headline = "Ready for semantic search. AI chat is optional."
    else:
        overall = "ready_optional"
        headline = "Complete model setup for AI-powered search and AI chat"
    return {
        "overall_status": overall,
        "headline": headline,
        "extraction_ready": extraction_ready,
        "ai_ready": ai_ready,
        "methods": {
            kind: _selected_method(readiness, kind)
            for kind in ("extractor", "synthesizer", "embedder", "enricher")
        },
        "providers": providers,
        "processor_models": processor_models(osii_root, readiness),
        "services": services,
        "service_control_available": service_control_available,
        "configuration": configuration_status(),
        "readiness": readiness,
    }


@router.get("/services")
def list_services():
    return _supervisor_request("GET", "/services")


@router.post("/services/{service_id}/test")
def check_service(service_id: str):
    """Probe only endpoints registered by the local service supervisor."""
    services = list_services().get("services", [])
    service = next((row for row in services if row["id"] == service_id), None)
    if not service or not service.get("url"):
        raise HTTPException(404, "Unknown service endpoint")
    url = service["url"].rstrip("/") + "/" + (service.get("health_path") or "/health").lstrip("/")
    try:
        response = requests.get(url, timeout=5, allow_redirects=False)
        return {"ok": 200 <= response.status_code < 300, "detail": f"HTTP {response.status_code}"}
    except requests.RequestException as exc:
        return {"ok": False, "detail": str(exc)}


@router.post("/services/{service_id}/{action}")
def control_service(service_id: str, action: str):
    if action not in {"start", "stop", "restart"}:
        raise HTTPException(status_code=404, detail="Unknown service action")
    return _supervisor_request("POST", f"/services/{service_id}/{action}")


@router.get("/services/{service_id}/logs")
def service_logs(service_id: str):
    return _supervisor_request("GET", f"/services/{service_id}/logs")


@router.post("/setup/dismiss")
def dismiss_home_setup(request: Request):
    import json
    from osii.domain.storage.atomic import atomic_write_text
    root = request.app.state.osii_root.resolve()
    atomic_write_text(root / "state" / "home.json", json.dumps({"setup_dismissed": True}))
    return {"setup": {"visible": False}}
