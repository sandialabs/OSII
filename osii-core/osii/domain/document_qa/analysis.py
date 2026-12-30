"""Publish inspectable Q&A results through the standard table and Analysis contracts."""

from collections import Counter
from hashlib import sha256
import json

from osii.domain.artifacts.products import product_path, product_provenance, publish_product, read_product
from osii.domain.processing.scope_batches import request_scope
from osii.domain.processing.table_analysis import MAX_TABLE_BYTES
from osii.domain.scopes.membership import list_scope_file_ids
from osii.processor_sdk import EnrichmentRequest, ProvenanceRef, TableArtifactData, TableColumn, TableInput
from osii.processors.field_counts import FieldCounts
from .candidates import Study

STRUCTURED = "toolchest.structured-evidence"


def selection(ids):
    members = sorted(set(ids))
    return {"documents": len(members), "membership": sha256(json.dumps(members).encode()).hexdigest()}


def offer(root, scope, study):
    info = selection(list_scope_file_ids(root, scope))
    if not info["documents"]:
        raise ValueError("No documents in this scope.")
    return {**info, "study": study.model_dump()}


def start(root, scope, question, target, study: Study, membership):
    from osii.domain.processing.scope_batches_local import submit
    return submit(root, {"scope": scope, "enricher_name": STRUCTURED,
                         "enricher_config": study.extraction()},
                  study={"question": question, "target": target, "membership": membership,
                         "study": study.model_dump()})


def evidence_table(result, question):
    keys = dict(value="Finding", kind="Attribution", quote="Statistic", excerpt="Source text",
                year="Year", period="Decade", document="Document", identity="File ID")
    table = TableArtifactData(title="AI evidence · " + question[:100], columns=[
        TableColumn(key=k, label=v) for k, v in keys.items()
    ], description="Blank findings retain documents with text in the denominator. Dates use folders or filenames.", rows=[])
    sources = result["sources"]
    seen = set()
    for candidate in result["accepted"]:
        fid = candidate["file_id"]
        seen.add(fid)
        source = sources[fid]
        table.rows.append({**{k: source.get(k, candidate.get(k, "")) for k in keys}, "identity": fid})
        table.row_provenance.append([ProvenanceRef(**{k: candidate[k] for k in ("file_id", "page", "char_start", "char_end")})])
    for fid, source in sources.items():
        if fid not in seen:
            table.rows.append({**{k: source.get(k, "") for k in keys}, "identity": fid})
            table.row_provenance.append([ProvenanceRef(file_id=fid)])
    return table


def count(scope, run_id, table, ref, grouped):
    """Use the same processor as Compare fields, against this exact evidence revision."""
    source = TableInput(**ref, data=table)
    if len(source.model_dump_json().encode()) > MAX_TABLE_BYTES:
        raise ValueError("The evidence table exceeds 4 MB. Choose a smaller collection.")
    target = request_scope(scope, [])
    target.metadata = {"table_input": source.model_dump(mode="json")}
    config = {"field": "value", "distinct": "identity", **({"group_by": "period"} if grouped else {})}
    req = EnrichmentRequest(request_id=run_id, scope=target, config=config)
    result = FieldCounts().enrich(req).artifacts[0].standard_data
    return result, config


def publish(storage, options, result, provenance):
    root, run_id, scope = storage.root, storage.run_id, provenance["scope"]
    details = {key: value for key, value in result.items() if key not in {"sources", "accepted"}}
    details.update(periods=dict(sorted(Counter(s["period"] for s in result["sources"].values()).items())),
                   study=options["study"], question=options["question"], model=options["target"]["model"],
                   accepted=len(result["accepted"]), matched_documents=len({r["file_id"] for r in result["accepted"]}))
    table = evidence_table(result, options["question"])
    key = f"qa-{run_id}"
    def save(label, data, meta):
        filename = f"{key}-{label}.json"
        if len(data.model_dump_json().encode()) > MAX_TABLE_BYTES:
            raise ValueError("The result exceeds 4 MB. Choose a smaller collection.")
        with product_provenance({**provenance, **meta}):
            revision = publish_product(root, product_path(root, scope, filename), data.model_dump(mode="json"))
        return {"filename": filename, "revision": revision["id"]}

    evidence = save("evidence", table, {"qa": details, "model_targets": {"chat": options["target"]}})
    if result["accepted"]:
        counts, config = count(scope, run_id, table, evidence, options["study"]["kind"] != "roles")
        details["counts"] = save("counts", counts, {
            "tool": FieldCounts.descriptor.name, "version": FieldCounts.descriptor.version,
            "operation": "analysis", "config": config, "input_product": evidence,
        })
    return {**details, "evidence": evidence}


def report(root, run):
    """Resolve the original revisions, even if newer results exist for this scope."""
    info = run["study_result"]
    def revision(ref):
        history = read_product(root, product_path(root, run["scope"], ref["filename"]))
        for item in history["revisions"]:
            if item["id"] == ref["revision"] and item["provenance"]["run_id"] == run["id"]:
                return item["data"]
        raise ValueError("This result was removed. Start a new analysis.")

    table = revision(info["evidence"])
    rows = []
    for item, refs in zip(table["rows"], table["row_provenance"], strict=True):
        if item["value"]:
            rows.append({**{k: v for k, v in item.items() if k != "identity"}, **refs[0]})
    rows.sort(key=lambda row: (row["year"] or "9999", row["document"], row["char_start"]))
    counts = revision(info["counts"])["rows"] if "counts" in info else []
    return {**info, "rows": rows, "groups": [
        {k: v for k, v in row.items() if k != "members"} for row in counts
    ]}
