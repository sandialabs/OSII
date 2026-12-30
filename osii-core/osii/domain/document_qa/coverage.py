"""Per-file accounting for queued Q&A, independent of the review strategy."""

from collections import Counter
import csv
from io import StringIO

from osii.domain.artifacts.products import product_path, product_provenance, publish_product, read_product
from osii.domain.processing.scope_batches_local import LocalBatchStorage
from osii.processor_sdk import ProvenanceRef, TableArtifactData, TableColumn
from osii.rag.strategies.comprehensive import references

PAGE_SIZE = 20


def filename(run_id):
    return f"qa-{run_id}-coverage.json"


def ledger(storage, sources):
    documents = {
        s["file_id"]: {
            **{k: s[k] for k in ("file_id", "filename", "sections", "full_chars")},
            "checked": 0, "completed": 0, "results": [], "findings": [],
            "outcome": "pending" if s["has_text"] else "missing",
        } for s in sources
    }
    for section in storage.map_results():
        document = documents[section["file_id"]]
        if not document["checked"] == section["start"] < section["end"] <= document["full_chars"]:
            raise ValueError("A section is missing or overlaps another section.")
        document["checked"] = section["end"]
        document["completed"] += 1
        document["results"].append(section)
        document["findings"].extend(section["findings"])
        if document["checked"] == document["full_chars"] and document["completed"] == document["sections"]:
            document["outcome"] = "found" if document["findings"] else "none"
    return list(documents.values())


def totals(documents):
    counts = Counter(d["outcome"] for d in documents)
    return {"examined": counts["found"] + counts["none"],
            **{k: counts[k] for k in ("found", "none", "missing", "pending", "failed")}}


def publish(root, documents, provenance):
    """Use a standard cited table without passing it through a size-limited model call."""
    fields = {"filename": "Document", "outcome": "Outcome", "sections": "Sections",
              "checked": "Characters examined", "full_chars": "Saved characters",
              "ref": "Citation", "observation": "Finding", "quote": "Source text"}
    rows, refs = [], []
    for doc in documents:
        for finding in doc["findings"] or [{}]:
            rows.append({k: doc.get(k, finding.get(k, "")) for k in fields})
            refs.append([ProvenanceRef(file_id=doc["file_id"], **{
                k: finding[k] for k in ("page", "char_start", "char_end") if k in finding
            })])
    table = TableArtifactData(
        title="Document Q&A · " + provenance["question"][:100],
        columns=[TableColumn(key=k, label=v) for k, v in fields.items()],
        rows=rows, row_provenance=refs,
    )
    name = filename(provenance["run_id"])
    with product_provenance(provenance):
        revision = publish_product(root, product_path(root, provenance["scope"], name), table.model_dump(mode="json"))
    return {"filename": name, "revision": revision["id"]}


def _saved(root, run):
    ref = run["study_result"]["evidence"]
    history = read_product(root, product_path(root, run["scope"], ref["filename"]))
    revision = next((r for r in history["revisions"] if r["id"] == ref["revision"]
                     and r["provenance"]["run_id"] == run["id"]), None)
    if not revision:
        raise ValueError("The coverage table is unavailable.")
    table = revision["data"]
    digests = {s["file_id"]: s["source_sha256"] for s in revision["provenance"]["inputs"]}
    documents = {}
    for row, refs in zip(table["rows"], table["row_provenance"], strict=True):
        fid = refs[0]["file_id"]
        doc = documents.setdefault(fid, {
            "file_id": fid, "findings": [], "completed": row["sections"], "source_sha256": digests[fid],
            **{k: row[k] for k in ("filename", "outcome", "sections", "checked", "full_chars")},
        })
        if row["ref"]:
            doc["findings"].append({**refs[0], **{k: row[k] for k in ("ref", "quote", "observation")}})
    return list(documents.values()), revision["provenance"]["answer"]


def export_csv(root, run):
    """One record per selected file from the exact completed revision."""
    documents, _ = _saved(root, run)
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["Filename", "Outcome", "Sections reviewed", "Characters examined", "Saved characters",
                     "Findings", "File ID", "Saved text SHA-256", "Run ID"])
    for doc in sorted(documents, key=lambda d: d["filename"].casefold()):
        name = doc["filename"]
        # Keep user-controlled filenames literal in spreadsheets.
        if name.lstrip().startswith(("=", "+", "-", "@")) or name.startswith(("\t", "\n", "\r")):
            name = "'" + name
        writer.writerow([name, doc["outcome"], doc["completed"], doc["checked"], doc["full_chars"],
                         len(doc["findings"]), doc["file_id"], doc["source_sha256"], run["id"]])
    return stream.getvalue()


def report(root, run, *, offset=0, outcome=None, query=""):
    answer = None
    if run["status"] == "done":
        documents, answer = _saved(root, run)
    else:
        storage = LocalBatchStorage(root, run["id"])
        documents = ledger(storage, storage.header()["source_inputs"])
        if run["status"] == "error" and run.get("failed_document"):
            failed = next((d for d in documents if d["file_id"] == run["failed_document"]), None)
            if failed:
                failed["outcome"] = "failed"
    refs = references(answer or "")
    cited = [{**f, "filename": d["filename"], "file_id": d["file_id"]}
             for d in documents for f in d["findings"] if f["ref"] in refs]
    filtered = sorted((d for d in documents if (not outcome or d["outcome"] == outcome)
                       and query.casefold() in d["filename"].casefold()), key=lambda d: d["filename"].casefold())
    return {
        **totals(documents), "model": run["model_targets"]["chat"]["model"],
        "answer": answer, "citations": cited, "matched": len(filtered), "limit": PAGE_SIZE,
        "documents": [{k: v for k, v in d.items() if k != "results"}
                      for d in filtered[offset:offset + PAGE_SIZE]],
    }
