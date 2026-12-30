"""Combine typed, cited table partitions without rereading the source text."""

from collections import defaultdict
from hashlib import sha256
import json

from osii.processor_sdk import TableArtifactData


def combine_tables(batches, processor, config):
    """Append in frozen map order. Each processor must emit every schema, even when empty."""
    from osii.domain.processing.table_analysis import MAX_TABLE_BYTES

    tables, sizes = {}, defaultdict(int)
    for batch in batches:
        seen = set()
        expected = set(tables)
        for item in batch["result"]["artifacts"]:
            key = item["id"]
            if not key or key in seen:
                raise ValueError("Expected a unique ID for each batch table")
            seen.add(key)
            table = TableArtifactData.model_validate(item["data"])
            if not all(table.row_provenance) or len(table.rows) != len(table.row_provenance):
                raise ValueError("Every combined table row needs a source")
            for refs in table.row_provenance:
                if any(not r.file_id or r.char_start is None or r.char_end is None
                       or r.char_end <= r.char_start for r in refs):
                    raise ValueError("Table evidence needs a file and a nonempty text span")
            # Bound memory while streaming, allowing for repeated headers on small partitions.
            payload = table.model_dump_json(include={"rows", "row_provenance"})
            sizes[key] += len(payload.encode()) - len(b'{"rows":[],"row_provenance":[]}')
            if sizes[key] > MAX_TABLE_BYTES:
                raise ValueError("Combined evidence exceeds 4 MB. Choose a smaller scope or fewer fields.")
            if key not in tables:
                tables[key] = table
            else:
                target = tables[key]
                if (target.title, target.columns) != (table.title, table.columns):
                    raise ValueError("Table schema changed between text batches")
                target.rows.extend(table.rows)
                target.row_provenance.extend(table.row_provenance)
        if not seen or (expected and seen != expected):
            raise ValueError("A batch is missing a required table")
    artifacts = []
    for key, table in tables.items():
        if len(table.model_dump_json().encode()) + 256 > MAX_TABLE_BYTES:
            raise ValueError("Combined evidence exceeds 4 MB. Choose a smaller scope or fewer fields.")
        identity = json.dumps([processor, config, key], sort_keys=True)
        digest = sha256(identity.encode()).hexdigest()[:20]
        artifacts.append({"id": f"table-{digest}--{processor}", "data": table.model_dump(mode="json")})
    return {"artifacts": artifacts}


def freeze_pages(root, documents):
    """Keep the page spans for this window alongside its frozen text, never for edited text."""
    from osii.domain.storage.filesystem import filesystem_path

    for doc in documents:
        if doc.get("representation") != "canonical":
            continue
        path = filesystem_path((root / doc["path"]).with_name("manifest.jsonl"))
        if not path.is_file():
            continue
        pages = []
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                entry = json.loads(line)
                if entry.get("kind") != "text":
                    continue
                span = entry.get("span") or {}
                page = (entry.get("source_origin") or {}).get("page")
                if not isinstance(page, int) or page < 1 or "char_end" not in span:
                    continue
                a = max(doc["char_start"], span.get("char_start", 0))
                b = min(doc["char_end"], span["char_end"])
                if a < b:
                    if pages and pages[-1][2] == page:
                        pages[-1][1] = max(b, pages[-1][1])
                    else:
                        pages.append([a, b, page])
        if pages:
            doc["pages"] = pages


def locate_pages(batch):
    """Attach original page numbers only after Core has validated and rebased offsets."""
    refs = defaultdict(list)
    for item in batch["result"]["artifacts"]:
        for row in item["data"].get("row_provenance", []):
            for ref in row:
                if ref.get("char_start") is not None:
                    refs[ref.get("file_id")].append(ref)
    for doc in batch["inputs"]:
        targets = refs.get(doc["file_id"], [])
        targets.sort(key=lambda r: r["char_start"], reverse=True)
        for start, end, page in doc.get("pages", []):
            while targets and targets[-1]["char_start"] < end:
                ref = targets.pop()
                if ref["char_start"] >= start:
                    ref["page"] = page
    return batch
