"""Generate a grounded Genesis data card from a bounded OSII scope.

This module deliberately does not browse an OSII library. Core supplies the
selected scope, documents, metadata, and extracted text through Processor API.
Governance, sensitivity, licensing, and usage-policy assertions are never
inferred from document text.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
import re
from typing import Any, Iterable

import yaml
from osii.processor_sdk import (
    Artifact,
    Capability,
    DatacardArtifactData,
    Enricher,
    EnrichmentRequest,
    EnrichmentResponse,
    ProcessorDescriptor,
    ProcessorKind,
)

_TEXT_TYPES = {
    "application/json",
    "application/xml",
    "application/yaml",
    "text/csv",
    "text/html",
    "text/markdown",
    "text/plain",
    "text/tab-separated-values",
    "text/xml",
    "text/yaml",
}
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")


def _clean(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    result = " ".join(value.split())
    return result or None


def _first(mapping: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value not in (None, "", [], {}):
            return value
    return None


def _document_metadata(document: Any) -> dict[str, Any]:
    metadata = document.metadata if isinstance(document.metadata, dict) else {}
    nested = metadata.get("document_metadata")
    return nested if isinstance(nested, dict) else metadata


def _field_value(metadata: dict[str, Any], key: str) -> Any:
    value = metadata.get(key)
    if isinstance(value, dict) and "value" in value:
        return value.get("value")
    return value


def _iso_date(value: Any) -> str | None:
    text = _clean(value)
    if not text:
        return None
    match = _DATE_RE.match(text)
    return match.group(0) if match else None


def _media_format(document: Any) -> str:
    media_type = _clean(document.media_type)
    if media_type and media_type != "application/octet-stream":
        return media_type
    suffix = Path(document.filename).suffix.lower().lstrip(".")
    return suffix or "unknown"


def _modality(media_type: str) -> str:
    if media_type.startswith("image/"):
        return "image"
    if media_type.startswith("audio/"):
        return "audio"
    if media_type.startswith("video/"):
        return "video"
    if media_type in _TEXT_TYPES or media_type.startswith("text/"):
        return "text"
    return "document"


def _iter_strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        clean = _clean(value)
        if clean:
            yield clean
    elif isinstance(value, list):
        for item in value:
            yield from _iter_strings(item)


def _wiki_payloads(scope_metadata: dict[str, Any]) -> list[dict[str, Any]]:
    """Return bounded, previously persisted enrichment artifacts supplied by Core.

    Core or another trusted orchestrator supplies these under
    ``ScopeInput.metadata.enrichment_artifacts``. The processor never reads the
    OSII store directly. Both persisted wrappers (``{data: ...}``) and bare
    standard artifact dictionaries are accepted.
    """
    raw = scope_metadata.get("enrichment_artifacts", [])
    if not isinstance(raw, list):
        return []
    payloads: list[dict[str, Any]] = []
    for item in raw[:100]:
        if not isinstance(item, dict):
            continue
        data = item.get("data", item)
        if isinstance(data, dict) and data.get("artifact_type") in {
            "wiki_markdown", "entity_list", "table"
        }:
            payloads.append(data)
    return payloads


def _markdown_section_lines(markdown: str, heading: str) -> list[str]:
    """Return normalized content lines from one level-two Markdown section."""
    wanted = heading.casefold()
    collecting = False
    content: list[str] = []
    for line in markdown.splitlines():
        if line.startswith("## "):
            if collecting:
                break
            collecting = line[3:].strip().casefold() == wanted
            continue
        if collecting and line.strip():
            content.append(line.strip())
    return content


def _markdown_section(markdown: str, heading: str) -> str | None:
    return _clean(" ".join(_markdown_section_lines(markdown, heading)))


def _markdown_section_items(markdown: str, heading: str) -> list[str]:
    """Parse bullets/paragraphs into clean, deduplicated scalar statements."""
    items: list[str] = []
    current: list[str] = []
    bullet = re.compile(r"^(?:[-*+] |\d+[.)]\s+)(.*)$")
    for line in _markdown_section_lines(markdown, heading):
        match = bullet.match(line)
        if match:
            if current:
                value = _clean(" ".join(current))
                if value:
                    items.append(value)
            current = [match.group(1)]
        elif current:
            current.append(line)
        else:
            value = _clean(line)
            if value:
                items.append(value)
    if current:
        value = _clean(" ".join(current))
        if value:
            items.append(value)
    normalized: list[str] = []
    seen: set[str] = set()
    for item in items:
        value = item if item.endswith((".", "!", "?")) else item + "."
        key = value.casefold()
        if key not in seen:
            seen.add(key)
            normalized.append(value)
    return normalized


_ORGANIZATION_MARKERS = {
    "agency", "association", "bureau", "center", "centre", "company",
    "corporation", "department", "institute", "institution", "laboratory",
    "limited", "ministry", "office", "organization", "university",
}
_NON_ORGANIZATION_ENDINGS = {
    "controller", "device", "document", "instrumentation system", "manual",
    "model", "motion control system", "platform", "product", "software", "system",
}
_LEGAL_SUFFIXES = {"co", "company", "corp", "corporation", "inc", "incorporated", "ltd", "limited", "llc"}


def _organization_key(name: str) -> str:
    words = re.findall(r"[a-z0-9]+", name.casefold())
    while words and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


def _looks_like_organization(name: str) -> bool:
    clean = name.casefold().strip(" .")
    words = set(re.findall(r"[a-z]+", clean))
    if words & _ORGANIZATION_MARKERS:
        return True
    return not any(clean.endswith(ending) for ending in _NON_ORGANIZATION_ENDINGS)


def _deduplicate_organizations(candidates: list[tuple[str, list[str]]]) -> list[str]:
    """Merge legal-name variants and explicit aliases, preserving specificity."""
    groups: list[dict[str, Any]] = []
    for name, aliases in candidates:
        names = [value for value in [name, *aliases] if _clean(value)]
        keys = {_organization_key(value) for value in names if _organization_key(value)}
        matching = [group for group in groups if group["keys"] & keys]
        if matching:
            group = matching[0]
            group["names"].update(names)
            group["keys"].update(keys)
            for extra in matching[1:]:
                group["names"].update(extra["names"])
                group["keys"].update(extra["keys"])
                groups.remove(extra)
        else:
            groups.append({"names": set(names), "keys": set(keys)})
    result: list[str] = []
    for group in groups:
        acceptable = [name for name in group["names"] if _looks_like_organization(name)]
        if not acceptable:
            continue
        # Prefer a full legal name over an acronym or shorter alias.
        result.append(max(acceptable, key=lambda value: (len(value.split()), len(value))))
    return result


def _wiki_information(scope_metadata: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "titles": [], "document_titles": [], "summaries": [],
        "concepts": [], "limitations": [], "organizations": [], "sources": [],
    }
    organization_candidates: list[tuple[str, list[str]]] = []
    document_title_candidates: list[str] = []
    for index, payload in enumerate(_wiki_payloads(scope_metadata), start=1):
        artifact_type = payload.get("artifact_type")
        title = _clean(payload.get("title"))
        source = title or f"wiki artifact {index}"
        result["sources"].append(source)
        if artifact_type == "wiki_markdown":
            markdown = payload.get("markdown")
            if not isinstance(markdown, str):
                continue
            if title:
                result["titles"].append(title.removesuffix(" — entities").removesuffix(" — concepts"))
            overview = _markdown_section(markdown, "Overview")
            if overview:
                result["summaries"].append(overview)
            result["limitations"].extend(_markdown_section_items(markdown, "Caveats"))
        elif artifact_type == "table":
            # The concept/entity wiki emits a grounded concept table with these
            # columns. Ignore unrelated tables rather than treating all rows as keywords.
            columns = payload.get("columns")
            keys = {
                column.get("key") for column in columns
                if isinstance(column, dict) and isinstance(column.get("key"), str)
            } if isinstance(columns, list) else set()
            if {"name", "summary", "evidence", "source_file_id"}.issubset(keys):
                for row in payload.get("rows", [])[:100]:
                    if isinstance(row, dict):
                        name = _clean(row.get("name"))
                        if name:
                            result["concepts"].append(name)
        elif artifact_type == "entity_list":
            for entity in payload.get("entities", [])[:100]:
                if not isinstance(entity, dict):
                    continue
                entity_type = str(entity.get("entity_type") or "").casefold().replace("_", " ")
                attributes = entity.get("attributes") if isinstance(entity.get("attributes"), dict) else {}
                confidence = str(attributes.get("confidence") or "").casefold()
                name = _clean(entity.get("name"))
                aliases = [
                    value for value in entity.get("aliases", [])
                    if isinstance(value, str) and _clean(value)
                ] if isinstance(entity.get("aliases"), list) else []
                if (
                    name
                    and entity_type in {"organization", "institution", "research organization", "facility"}
                    and confidence in {"high", "medium"}
                    and _looks_like_organization(name)
                ):
                    organization_candidates.append((name, aliases))
                if (
                    name
                    and entity_type in {"document", "manual", "report", "publication"}
                    and confidence == "high"
                    and not re.fullmatch(
                        r"revision\s+[a-z0-9.-]+", name, re.IGNORECASE
                    )
                ):
                    document_title_candidates.append(name)
    result["organizations"] = _deduplicate_organizations(organization_candidates)
    title_counts = Counter(document_title_candidates)
    result["document_titles"] = [
        title
        for title, _ in sorted(
            title_counts.items(),
            key=lambda item: (
                -item[1],
                -len(item[0].split()),
                -len(item[0]),
                item[0].casefold(),
            ),
        )
    ]
    for key in (
        "titles", "document_titles", "summaries", "concepts", "limitations", "sources"
    ):
        result[key] = list(dict.fromkeys(result[key]))
    return result


def _keywords(
    scope_metadata: dict[str, Any], documents: list[Any], wiki: dict[str, Any]
) -> list[str]:
    values: list[str] = []
    values.extend(_iter_strings(_first(scope_metadata, "keywords", "tags")))
    values.extend(wiki["concepts"])
    for document in documents:
        metadata = _document_metadata(document)
        values.extend(_iter_strings(_first(metadata, "keywords", "tags", "science_domain")))
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        key = value.casefold()
        if key not in seen:
            seen.add(key)
            result.append(value)
    return result[:50]


def _summary(scope: Any, wiki: dict[str, Any]) -> str:
    metadata = scope.metadata if isinstance(scope.metadata, dict) else {}
    supplied = _clean(_first(metadata, "description", "summary", "dataset_summary"))
    if supplied:
        return supplied
    if wiki["summaries"]:
        return wiki["summaries"][0]
    types = Counter(_media_format(document) for document in scope.documents)
    type_text = ", ".join(f"{count} {name}" for name, count in sorted(types.items()))
    return (
        f"OSII {scope.scope_type} containing {len(scope.documents)} document(s)"
        + (f" ({type_text})." if type_text else ".")
    )


def _filename_title(filename: str) -> str | None:
    stem = Path(filename).stem.replace("_", " ").replace("-", " ")
    return _clean(stem)


def _name(scope: Any, wiki: dict[str, Any]) -> str:
    """Resolve names while preserving reviewed collection and document identity."""
    metadata = scope.metadata if isinstance(scope.metadata, dict) else {}
    reviewed = _clean(_first(metadata, "name", "title", "display_name"))
    if reviewed:
        return reviewed
    if len(scope.documents) == 1:
        document = scope.documents[0]
        document_metadata = _document_metadata(document)
        title = next(
            (
                clean
                for key in ("descriptive_title", "title", "document_title")
                if (clean := _clean(_field_value(document_metadata, key)))
            ),
            None,
        )
        if title:
            return title
        if scope.scope_type == "object" and wiki["document_titles"]:
            return wiki["document_titles"][0]
        filename_title = _filename_title(document.filename)
        if filename_title:
            return filename_title
    return (wiki["titles"][0] if wiki["titles"] else None) or scope.scope_id


def _authors(documents: list[Any]) -> list[dict[str, Any]]:
    names: list[str] = []
    for document in documents:
        value = _field_value(_document_metadata(document), "author")
        names.extend(_iter_strings(value))
    unique = list(dict.fromkeys(names))
    # OSII currently records many authors as unstructured strings. Mapping a
    # string into given/family names would be speculative, so preserve it as an
    # organization agent until richer structured identity metadata is supplied.
    return [{"organization": {"name": name, "role": ["Data_Curation"]}} for name in unique[:50]]


def _source_data(documents: list[Any]) -> list[dict[str, Any]]:
    result = []
    for document in documents:
        item: dict[str, Any] = {
            "name": document.filename,
            "relationship": "IsSourceOf",
            "identifier": {
                "type": "unregistered",
                "value": document.file_id or document.filename,
            },
        }
        media_type = _clean(document.media_type)
        if media_type:
            item["description"] = f"OSII source document ({media_type})."
        result.append(item)
    return result


def _size(document: Any) -> int | None:
    metadata = document.metadata if isinstance(document.metadata, dict) else {}
    for key in ("size_bytes", "byte_size", "uncompressed_bytes", "file_size"):
        value = metadata.get(key)
        if isinstance(value, int) and value >= 0:
            return value
    return None


def _dates(scope: Any) -> dict[str, str]:
    values: list[str] = []
    metadata = scope.metadata if isinstance(scope.metadata, dict) else {}
    for key in ("created_utc", "updated_utc", "created_date", "updated_date"):
        date = _iso_date(metadata.get(key))
        if date:
            values.append(date)
    for document in scope.documents:
        doc_meta = _document_metadata(document)
        date = _iso_date(_field_value(doc_meta, "date"))
        if date:
            values.append(date)
    if not values:
        return {}
    return {"data_collection_start": min(values), "data_collection_end": max(values)}


def _processing_steps(documents: list[Any]) -> str:
    processors: set[str] = set()
    for document in documents:
        metadata = document.metadata if isinstance(document.metadata, dict) else {}
        for key in ("processor", "metadata_processor", "extraction_processor"):
            value = _clean(metadata.get(key))
            if value:
                processors.add(value)
    base = "Documents were ingested into OSII and supplied through the bounded Processor API scope."
    if processors:
        base += " Recorded processors: " + ", ".join(sorted(processors)) + "."
    return base


class DatacardGenerator(Enricher):
    """Create deterministic YAML without making governance assertions."""

    descriptor = ProcessorDescriptor(
        name="osii.datacard-generator",
        version="0.1.0",
        display_name="Genesis data-card generator",
        description=(
            "Builds a minimal Genesis discoverability card plus derived dataset-scale, "
            "interoperability, and provenance metadata from an explicit OSII scope."
        ),
        kind=ProcessorKind.ENRICHER,
        capabilities=Capability(
            scope_types=["object", "folder", "collection", "root"],
            output_kinds=["datacard", "yaml"],
        ),
        config_schema={
            "type": "object",
            "properties": {
                "project": {"type": "string", "default": "OSII"},
                "language": {"type": "string", "default": "en"},
                "template_version": {"type": "string", "default": "latest"},
            },
            "additionalProperties": False,
        },
    )

    def enrich(self, request: EnrichmentRequest) -> EnrichmentResponse:
        scope = request.scope
        documents = scope.documents
        metadata = scope.metadata if isinstance(scope.metadata, dict) else {}
        now = datetime.now(UTC).date().isoformat()
        wiki = _wiki_information(metadata)
        name = _name(scope, wiki)
        safe_name = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-") or "osii-scope"
        filename = f"genesis_datacard_{safe_name}.yaml"

        byte_sizes = [size for document in documents if (size := _size(document)) is not None]
        formats = sorted({_media_format(document) for document in documents})
        modalities = sorted({_modality(_media_format(document)) for document in documents})
        keywords = _keywords(metadata, documents, wiki)
        authors = _authors(documents)
        dates = _dates(scope)

        discoverability: dict[str, Any] = {
            "datacard": {
                "template_version": str(request.config.get("template_version", "latest")),
                "datacard_version": "0.1.0",
                "filename": filename,
                "language": str(request.config.get("language", "en")),
                "id": {"type": "unregistered", "value": f"osii:{scope.scope_type}:{scope.scope_id}"},
                "creation_method": "Automated",
                "created_date": now,
                "updated_date": now,
                "change_log": [{"change_date": now, "datacard_version": "0.1.0", "summary": "Generated automatically from an OSII scope."}],
                "created_by": [{
                    "contribution_date": now,
                    "description": "Generated deterministically from metadata supplied by OSII Core.",
                    "creator": {"software": {
                        "name": self.descriptor.display_name,
                        "version": self.descriptor.version,
                        "relationship": "IsCreatedBy",
                        "role": ["Data_Curation"],
                        "identifier": {"type": "unregistered", "value": self.descriptor.name},
                    }},
                }],
            },
            "identification": {
                "name": name,
                "project": str(request.config.get("project", "OSII")),
                "version": _clean(_first(metadata, "version", "dataset_version")) or "1.0",
                "primary_id": {"type": "unregistered", "value": scope.scope_id},
            },
            "dataset_description": {
                "dataset_summary": _summary(scope, wiki),
                "keywords": keywords or ["OSII"],
            },
            "product_type": "Data",
            "release_status": "Draft",
            "workflow": {"state": "In Preparation"},
        }
        if authors:
            discoverability["authors"] = authors
        if wiki["limitations"]:
            discoverability["dataset_description"]["limitations"] = " ".join(
                wiki["limitations"]
            )
        if wiki["organizations"]:
            discoverability["research_organizations"] = [
                {"name": organization} for organization in wiki["organizations"]
            ]

        interoperability: dict[str, Any] = {
            "data_structure": {
                "formats": formats or ["unknown"],
                "modalities": modalities or ["document"],
                "encoding": "mixed" if len(formats) > 1 else (formats[0] if formats else "unknown"),
            },
            "provenance": {
                "source_data": _source_data(documents),
                "processing_steps": _processing_steps(documents),
                "was_generated_by": self.descriptor.name,
                "software_environment": {
                    "notes": f"Generated by {self.descriptor.name} {self.descriptor.version} through OSII Processor API v1."
                },
            },
        }
        if dates:
            interoperability["dates"] = dates

        card: dict[str, Any] = {
            "xCard": {"card_type": "dataset"},
            "supports_discoverability": "Yes",
            "supports_accessibility": "Yes",
            "supports_interoperability": "Yes",
            "supports_reusability": "No",
            "supports_governed_use": "No",
            "supports_ai_usability": "No",
            "discoverability": discoverability,
            "accessibility": {
                "access": {"current_location": f"osii://{scope.scope_type}/{scope.scope_id}"},
                "access_policy": {
                    "access_level": "Restricted",
                    "access_restrictions": "Access is controlled by the active OSII deployment; policy requires human confirmation.",
                },
                "dataset_scale": {
                    "record_count": len(documents),
                    "record_unit": "documents",
                    **({"uncompressed_bytes": sum(byte_sizes)} if len(byte_sizes) == len(documents) else {}),
                },
            },
            "interoperability": interoperability,
        }

        yaml_text = yaml.safe_dump(card, sort_keys=False, allow_unicode=True)
        digest = sha256(yaml_text.encode("utf-8")).hexdigest()
        warnings = [
            "Sensitivity, classification, privacy, export control, licensing, release approval, and AI-use permissions require human review and were not inferred."
        ]
        if len(byte_sizes) != len(documents):
            warnings.append("Dataset byte total was omitted because one or more documents lacked a recorded byte size.")

        field_provenance = {
            "direct": ["collection/scope name", "scope ID", "document filenames", "media types", "document metadata"],
            "calculated": ["document count", "byte total", "formats", "modalities", "date range", "card checksum", "xCard.card_type"],
            "configured": ["project", "language", "template version"],
            "wiki_extracted": [
                item for item in (
                    "dataset name" if wiki["document_titles"] or wiki["titles"] else None,
                    "dataset summary" if wiki["summaries"] else None,
                    "keywords" if wiki["concepts"] else None,
                    "limitations" if wiki["limitations"] else None,
                    "research organization candidates" if wiki["organizations"] else None,
                ) if item
            ],
            "human_required": ["sensitivity", "privacy", "export control", "rights", "license", "release approval", "AI-use policy"],
        }
        return EnrichmentResponse(
            request_id=request.request_id,
            processor=self.descriptor,
            artifacts=[Artifact(
                id="genesis-datacard",
                kind="datacard",
                media_type="application/json",
                standard_data=DatacardArtifactData(
                    title=f"Genesis data card for {name}",
                    schema_family="Genesis data card",
                    schema_version=str(request.config.get("template_version", "latest")),
                    card=card,
                    rendered_yaml=yaml_text,
                    field_provenance=field_provenance,
                ),
                metadata={
                    "filename": filename,
                    "rendered_media_type": "application/yaml",
                    "sha256": digest,
                    "schema_family": "Genesis data card",
                    "scope_type": scope.scope_type,
                    "scope_id": scope.scope_id,
                },
                source_origin={"scope_type": scope.scope_type, "scope_id": scope.scope_id},
            )],
            metadata={
                "document_count": len(documents),
                "known_byte_size_count": len(byte_sizes),
                "formats": formats,
                "modalities": modalities,
                "field_provenance": field_provenance,
                "wiki_sources": wiki["sources"],
            },
            warnings=warnings,
        )
