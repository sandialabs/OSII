"""The dashboard's closed tool catalog and validated model outputs."""

from __future__ import annotations

from datetime import date
import json
import math
import os
from pathlib import Path
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import uuid4

import requests
from pydantic import Field, TypeAdapter, model_validator

from osii.configuration import load_models_config, model_connection
from osii.domain.research import source_link, ReportSource
from osii.domain.storage.commits import text_digest
from osii.model_gateway_tokens import issue_model_gateway_token
from osii.processor_sdk.models import BaseModel

FieldType = Literal["string", "number", "boolean", "date"]
Name = Annotated[str, Field(min_length=1, max_length=100)]
Identifier = Annotated[str, Field(min_length=1, max_length=200)]
Value = str | float | int | bool | None

TOOL_NAMES = {"extract": "Extract fields from reports", "filter": "Search and filter rows",
              "summarize": "Summarize matching rows"}


class CustomField(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    label: Name
    data_type: FieldType
    instruction: str = Field(min_length=1, max_length=300)


class Extraction(BaseModel):
    kind: Literal["extract"]
    title: Name
    fields: list[CustomField] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def distinct_fields(self):
        if len({field.key for field in self.fields}) != len(self.fields):
            raise ValueError("Field keys must be unique")
        return self


class Predicate(BaseModel):
    field: Identifier
    operator: Literal["contains", "equals", "at_most", "at_least", "is_empty"]
    value: str = Field(default="", max_length=300)


class Filter(BaseModel):
    kind: Literal["filter"]
    title: Name
    query: str = Field(default="", max_length=300)
    rules: list[Predicate] = Field(default_factory=list, max_length=8)
    match: Literal["all", "any"] = "all"
    label: str = Field(default="", max_length=100)

    @model_validator(mode="after")
    def label_needs_predicate(self):
        if self.label and not (self.query.strip() or self.rules):
            raise ValueError("Add search terms or rules before labeling matching rows")
        return self


class Summary(BaseModel):
    kind: Literal["summarize"]
    title: Name
    instruction: str = Field(min_length=1, max_length=400)


Tool = Annotated[Extraction | Filter | Summary, Field(discriminator="kind")]


class DraftRequest(BaseModel):
    model: Identifier
    message: str = Field(min_length=1, max_length=2000)
    recent_tools: list[Tool] = Field(default_factory=list, max_length=3)
    connection: str = Field(default="", max_length=64)
    confirmed: bool = False


class DraftResponse(BaseModel):
    message: str = Field(min_length=1, max_length=380)
    tool: Tool | None


class ToolProposal(BaseModel):
    tool: Tool | None


class ToolRequest(BaseModel):
    collection_id: Identifier
    tool: Tool
    model: Identifier | None = None
    source_table: Identifier | None = None
    sample: bool = False

    @model_validator(mode="after")
    def compatible(self):
        if isinstance(self.tool, Extraction):
            if self.source_table:
                raise ValueError("Extract fields reads collection documents")
        elif not self.source_table or self.sample:
            raise ValueError("This tool needs a kept table from the collection")
        if not isinstance(self.tool, Filter) and not self.model:
            raise ValueError("Select a writing model")
        return self


class RunRequest(ToolRequest):
    prepared: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirmed: bool = False


def target(root: Path, alias: str) -> dict:
    connection = model_connection(alias, root)
    if not connection or "chat" not in connection.get("capabilities", []):
        raise ValueError("Choose a configured chat model")
    address = urlsplit(connection.get("base_url") or "")
    provider = connection.get("type")
    if (not address.hostname or address.username is not None or address.password is not None
            or not connection.get("model") or provider not in {"ollama-local", "openai-compatible"}):
        raise ValueError("The selected writing model needs a configured connection")
    # Compatible HTTP endpoints can proxy upstream. Only native loopback Ollama
    # qualifies for local mode in the pilot.
    local = provider == "ollama-local" and address.hostname in {"localhost", "127.0.0.1", "::1"}
    return {"alias": alias, "model": connection["model"], "destination": address.netloc,
            "remote": not local, "ollama": provider == "ollama-local",
            "fingerprint": text_digest(json.dumps(connection, sort_keys=True))}


def model_catalog(root: Path) -> dict:
    config = load_models_config(root)
    models = []
    for alias in config.get("models", {}):
        try:
            models.append(target(root, alias))
        except ValueError:
            continue
    return {"models": models, "default": config.get("defaults", {}).get("chat")}


def complete(root: Path, connection: dict, instructions: str, data: dict, schema):
    """Run one tool-free chat call through the bound OSII gateway."""
    if connection != target(root, connection["alias"]):
        raise RuntimeError("The model connection changed. Review the destination and redo the tool.")
    adapter = TypeAdapter(schema)
    token = issue_model_gateway_token(tool_id="dashboard-builder", job_id=uuid4().hex,
        bindings={"chat": connection["alias"]}, max_requests=1,
        connection_fingerprints={"chat": connection["fingerprint"]})
    gateway = os.getenv("OSII_MODEL_GATEWAY_PUBLIC_URL", "http://127.0.0.1:8095/v1").rstrip("/")
    system = f"{instructions}\nReturn only JSON that matches: {json.dumps(adapter.json_schema(), ensure_ascii=False)}"
    body = {"model": connection["alias"], "temperature": 0, "max_tokens": 1600,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": json.dumps(data, ensure_ascii=False)}]}
    if connection["ollama"]:
        body["response_format"] = {"type": "json_schema",
            "json_schema": {"name": "dashboard_result", "schema": adapter.json_schema()}}
    try:
        response = requests.post(f"{gateway}/chat/completions", headers={"Authorization": f"Bearer {token}"},
            json=body,
            timeout=(5, 90), allow_redirects=False)
        response.raise_for_status()
        choice = response.json()["choices"][0]
        raw = choice["message"]["content"].strip()
        if choice.get("finish_reason") == "length" or len(raw) > 20000:
            raise ValueError("Incomplete output")
        if raw.startswith("```json") and raw.endswith("```"):
            raw = raw[7:-3].strip()
        return adapter.validate_json(raw)
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise RuntimeError("The model did not return a usable result. Redo the tool or choose another model.") from None


def draft_tool(root: Path, request: DraftRequest) -> DraftResponse:
    connection = target(root, request.model)
    if connection["fingerprint"] != request.connection or (connection["remote"] and not request.confirmed):
        raise ValueError("Review the model connection before sending this message")
    proposal = complete(root, connection,
        "Help a user assemble an OSII dashboard. Propose at most one tool. "
        "An extract tool reads a user-selected collection and defines reusable fields. "
        "Filter searches a previously kept table. Summarize writes a cited summary from a kept table. "
        "Use a null tool for questions or unsupported requests.",
        {"request": request.message, "recent_tools": [tool.model_dump() for tool in request.recent_tools]},
        ToolProposal)
    if proposal.tool is None:
        return DraftResponse(message="Available tools can extract fields, search tables, or summarize matching rows.", tool=None)
    return DraftResponse(message=f"Added “{proposal.tool.title}” as a draft. Review its settings before running it.",
                         tool=proposal.tool)


class Finding(BaseModel):
    key: Identifier
    value: Value
    quote: str = Field(min_length=1, max_length=500)


class ExtractionAnswer(BaseModel):
    findings: list[Finding] = Field(max_length=8)


class SummaryPoint(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    evidence: list[Identifier] = Field(min_length=1, max_length=5)


class SummaryAnswer(BaseModel):
    points: list[SummaryPoint] = Field(max_length=12)


def is_typed(value, data_type):
    if data_type == "string":
        return isinstance(value, str) and bool(value.strip()) and len(value) <= 500
    if data_type == "number":
        return type(value) in {int, float} and abs(value) <= 1e15 and math.isfinite(value)
    if data_type == "boolean":
        return type(value) is bool
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def verified_findings(fields: list[CustomField], source: dict, start: int, end: int,
                      answer: ExtractionAnswer):
    types = {field.key: field.data_type for field in fields}
    chunk = source["text"][start:end]
    findings, rejected = [], set()
    for finding in answer.findings:
        field_type = types.get(finding.key)
        if field_type is None or not is_typed(finding.value, field_type):
            rejected.add(finding.key if field_type else "unknown field")
            continue
        quote = finding.quote.strip()
        offset = _unique_offset(chunk, quote)
        if field_type == "string" and (offset < 0 or finding.value not in quote):
            quote = finding.value
            offset = _unique_offset(chunk, quote)
        if offset < 0:
            rejected.add(finding.key)
            continue
        left = start + offset
        right = left + len(quote)
        segment = next((entry for entry in source["segments"]
            if entry["char_start"] is not None and entry["char_end"] is not None
            and entry["char_start"] <= left < right <= entry["char_end"]), None)
        page = segment["source_origin"].get("page") if segment else None
        ref = {"file_id": source["file_id"], "char_start": left, "char_end": right,
               "segment_id": segment["segment_id"] if segment else None,
               "page": page if type(page) is int and page > 0 else None,
               "source_origin": {"representation_id": source["representation_id"],
                                 "text_sha256": source["text_sha256"]}}
        findings.append((finding.key, finding.value, ref))
    return {"findings": findings, "rejected": sorted(rejected)}


def _unique_offset(text: str, quote: str) -> int:
    start = text.find(quote)
    return start if quote and start >= 0 and text.find(quote, start + 1) < 0 else -1


def reference_link(ref: dict) -> str:
    origin = ref["source_origin"]
    return source_link(ReportSource(id="S1", file_id=ref["file_id"], filename="", source_relpath="",
        representation_id=origin["representation_id"], text_sha256=origin["text_sha256"],
        char_start=ref["char_start"], char_end=ref["char_end"], excerpt="",
        page=ref.get("page"), segment_id=ref.get("segment_id")))


def _predicate(rule: Predicate, field_type: str):
    if rule.operator == "is_empty":
        return lambda value: value is None
    if rule.operator == "contains":
        if field_type != "string" or not rule.value.strip():
            raise ValueError("Contains requires a text field and search value")
        return lambda value: isinstance(value, str) and rule.value.casefold() in value.casefold()
    if rule.operator in {"at_most", "at_least"} and field_type not in {"number", "date"}:
        raise ValueError("Range comparisons require a number or date field")
    operand: Value = rule.value.strip()
    if field_type == "number":
        try:
            operand = float(operand)
        except ValueError:
            raise ValueError("Enter a valid number for the rule") from None
    if field_type == "boolean":
        operand = {"true": True, "false": False}.get(operand.lower())
    if not is_typed(operand, field_type):
        raise ValueError("The rule value does not match its field type")
    if rule.operator == "equals":
        return lambda value: value == operand
    if rule.operator == "at_most":
        return lambda value: value is not None and value <= operand
    return lambda value: value is not None and value >= operand


def filter_table(tool: Filter, table: dict) -> dict:
    fields = {column["key"]: column["data_type"]
              for column in table["columns"] if not column["key"].startswith("_")}
    predicates = []
    for rule in tool.rules:
        if rule.field not in fields:
            raise ValueError("Choose a field from the input table")
        predicates.append((rule.field, _predicate(rule, fields[rule.field])))
    terms = tool.query.casefold().split()
    match = all if tool.match == "all" else any
    rows, provenance = [], []
    for row, refs in zip(table["rows"], table["row_provenance"], strict=True):
        text = " ".join(str(row[key]) for key in fields if isinstance(row.get(key), str)).casefold()
        passed = all(term in text for term in terms) and (
            not predicates or match(test(row.get(key)) for key, test in predicates))
        if tool.label:
            row = {**row, "_label": tool.label if passed else None}
        if passed or tool.label:
            rows.append(row)
            provenance.append(refs)
    columns = [column for column in table["columns"] if not (tool.label and column["key"] == "_label")]
    if tool.label:
        columns.append({"key": "_label", "label": "Label", "data_type": "string"})
    return {**table, "title": tool.title, "columns": columns, "rows": rows,
            "row_provenance": provenance}


def markdown_text(value: str) -> str:
    return re.sub(r"([\\\x60*_[\]<>~|#!()])", r"\\\1", " ".join(value.split()))
