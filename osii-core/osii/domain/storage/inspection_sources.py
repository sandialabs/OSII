"""Read saved evidence into a private, disposable SQLite projection.

Use a positive field list at every boundary. In particular the job database,
processor configs, prompts, document bodies and vectors never enter this DB.
"""

from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import tomllib

from .database_query import QueryUnavailable


# SQL clients see exactly these columns. IDs are scoped to the open library.
SCHEMA = {
    "text_versions": """file_id TEXT, variant_id TEXT, processor TEXT, version TEXT,
        status TEXT, created_at TEXT, text_chars INTEGER, text_sha256 TEXT,
        is_primary INTEGER, run_id TEXT, model TEXT, method TEXT, page_ocr_count INTEGER""",
    "product_revisions": """file_id TEXT, path TEXT, product TEXT, revision_id TEXT,
        is_current INTEGER, origin TEXT, created_at TEXT, processor TEXT, version TEXT,
        model TEXT, run_id TEXT, input_id TEXT, input_sha256 TEXT, parent TEXT,
        needs_review INTEGER, input_state TEXT, method TEXT, commit_id TEXT, active INTEGER,
        title TEXT, operation TEXT, model_source TEXT""",
    "file_runs": """file_id TEXT, run_id TEXT, workflow TEXT, status TEXT, started_at TEXT,
        finished_at TEXT, extractor TEXT, synthesizer TEXT, enricher TEXT, model TEXT,
        extraction_id TEXT, text_sha256 TEXT, steps TEXT, plan_id TEXT, ordinal INTEGER, embedding_status TEXT""",
    "embedding_coverage": """file_id TEXT, index_id TEXT, model TEXT, provider TEXT,
        input_id TEXT, representation TEXT, chunks INTEGER, truncated INTEGER""",
    "document_coverage": """file_id TEXT, filename TEXT, source_relpath TEXT, status TEXT,
        extractor TEXT, primary_id TEXT, text_chars INTEGER, text_versions INTEGER, edited INTEGER,
        summary_origin TEXT, summary_processor TEXT, summary_model TEXT,
        products INTEGER, revisions INTEGER, indexes INTEGER, chunks INTEGER,
        runs INTEGER, failures INTEGER, unlinked INTEGER, changed_inputs INTEGER, flagged TEXT, page_ocr_count INTEGER""",
}


def _obj(value):
    return value if isinstance(value, dict) else {}


def _label(value):
    return value[:512] if isinstance(value, str) and value else None


def _model_evidence(provenance):
    """A gateway binding can be echoed as metadata.model. Resolve only saved targets."""
    targets = _obj(provenance.get("models") or provenance.get("model_targets"))
    reported = _label(provenance.get("model"))
    if reported:
        bindings = [t for t in targets.values() if _obj(t).get("alias") == reported]
        if not bindings:
            return reported, "reported"
        names = {_label(t.get("model")) for t in bindings}
        target = names.pop() if len(names) == 1 else None
        return target, "target" if target else None
    names = dict.fromkeys(name for t in targets.values() if (name := _label(_obj(t).get("model"))))
    return (", ".join(names), "target") if names else (None, None)


def _local(root, *parts):
    path = root.joinpath(*parts)
    if not path.resolve().is_relative_to(root):
        raise ValueError("Outside the library")
    return path


@contextmanager
def _source(root, name):
    path = _local(root, "state", name + ".sqlite3")
    if not path.exists():
        raise FileNotFoundError
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        yield db


def _text(db, root, doc):
    fid = doc["file_id"]
    if fid in ("", ".", "..") or "/" in fid or "\\" in fid:
        raise ValueError
    if not (root / "objects" / fid).is_dir():
        return
    obj = _local(root, "objects", fid)
    edited = _local(root, obj, "edited_text.json").is_file()
    index = _local(root, obj, "extractions", "index.json")
    # Per-file commits can precede the next catalog rebuild.
    if index.is_file():
        content = json.loads(index.read_text(encoding="utf-8"))
        rows = []
        for item in content["variants"]:
            vid = item["id"]
            if vid in ("", ".", "..") or "/" in vid or "\\" in vid:
                raise ValueError
            tool = _obj(item.get("extractor"))
            path = _local(root, obj, "extractions", vid, "provenance.toml")
            config = {}
            if path.is_file():
                try:
                    config = _obj(tomllib.loads(path.read_text(encoding="utf-8")).get("config"))
                except (ValueError, OSError):
                    db.execute("INSERT OR IGNORE INTO warnings VALUES ('Some extractor details could not be read.')")
            used = _obj(config.get("pdf_ocr")).get("used")
            rows.append((fid, vid, _label(tool.get("name")), _label(tool.get("version")),
                         _label(item.get("status")), _label(item.get("created_utc")), int(item.get("text_chars") or 0),
                         _label(item.get("text_sha256")), vid == content.get("primary_id"), _label(config.get("run_id")),
                         _model_evidence(config)[0], _label(config.get("processing_method")),
                         len(used) if isinstance(used, list) else 0))
        db.execute("DELETE FROM text_versions WHERE file_id=?", (fid,))
        db.executemany("INSERT INTO text_versions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    elif not db.execute("SELECT 1 FROM text_versions WHERE file_id=?", (fid,)).fetchone():
        text = _local(root, obj, "text.txt")
        if text.is_file() and text.stat().st_size:
            db.execute("""INSERT INTO text_versions(file_id,variant_id,processor,version,is_primary,status)
                VALUES (?,'canonical',?,?,1,?)""", (fid, doc["extractor_name"], doc["extractor_version"], doc["status"]))
    if _local(root, obj, "synth.txt").is_file():
        db.execute("UPDATE files SET has_summary=1 WHERE file_id=?", (fid,))
    stale = _local(root, obj, "artifact_staleness.json")
    if stale.is_file():
        flags = _obj(json.loads(stale.read_text(encoding="utf-8")).get("stale"))
        flagged = ", ".join(k for k in ("embeddings", "search_chunks", "syntheses", "enrichments", "document_metadata") if flags.get(k))
        db.execute("UPDATE files SET flagged=? WHERE file_id=?", (flagged, fid))
    if edited:
        db.execute("UPDATE files SET edited=1 WHERE file_id=?", (fid,))


def _products(db, history, warnings):
    for path, active, manifest in history.execute(
        "SELECT path,active,manifest FROM product_history WHERE path LIKE 'objects/%/%'"
    ):
        _, fid, tail = path.split("/", 2)
        try:
            content = json.loads(manifest)
            rows = []
            for rev in content["revisions"]:
                p = _obj(rev.get("provenance"))
                tool = _obj(p.get("processor"))
                inputs = p.get("inputs")
                item = _obj(inputs[0]) if isinstance(inputs, list) and len(inputs) == 1 else {}
                item = item if item.get("file_id") == fid else {}
                source_id = ("edited" if item.get("representation") == "edited" else
                             item.get("representation_id") or item.get("extraction_id"))
                data = _obj(rev.get("data"))
                product = "summary" if tail == "synth.txt" else Path(tail).stem.split("--")[0]
                if product.startswith("table-") and data.get("artifact_type") == "table":
                    product = "table"
                model, model_source = _model_evidence(p)
                rows.append((fid, path, product, rev["id"], bool(active and rev["id"] == content.get("current")),
                             _label(rev.get("origin")), _label(rev.get("created_at")),
                             _label(tool.get("name") or p.get("tool") or p.get("processor")),
                             _label(tool.get("version") or p.get("version")), model,
                             _label(p.get("run_id") or p.get("batch_run_id")),
                             _label(p.get("input_extraction_id") or source_id),
                             _label(p.get("input_text_sha256") or item.get("text_sha256") or item.get("source_sha256")),
                             _label(rev.get("parent")), bool(rev.get("grounding_needs_review")), "unknown",
                             _label(p.get("processing_method")), _label(p.get("commit_id")), active,
                             _label(data.get("title")), _label(p.get("operation") or tool.get("kind")),
                             model_source))
            if active and not any(r[4] for r in rows):
                raise ValueError
            db.executemany("INSERT INTO product_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        except (TypeError, ValueError, KeyError, AttributeError, sqlite3.ProgrammingError):
            warnings.add("Some product histories are unreadable. Coverage is incomplete.")


def _runs(db, jobs, warnings):
    split = jobs.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='run_items'").fetchone()
    for rid, data in jobs.execute("SELECT id,data_json FROM runs"):
        try:
            run = json.loads(data)
            db.execute("INSERT INTO run_ids VALUES (?)", (rid,))
            target = _obj(run.get("model_targets"))
            plan = _label(run.get("processing_plan_id"))

            def record(item, fid, status, ordinal=None):
                steps = {k: v for k, v in _obj(item.get("steps")).items()
                         if k in {"source", "extraction", "synthesizer", "enricher", "embedding", "indexing"}
                         and isinstance(v, str)}
                db.execute("INSERT INTO file_runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL)", (
                    fid, rid, _label(run.get("workflow")), status,
                    _label(item.get("started_at") or run.get("started_at") or run.get("created_at")),
                    _label(item.get("finished_at") or run.get("finished_at")),
                    _label(item.get("extractor")), _label(item.get("synthesizer")),
                    _label(item.get("enricher") or (run.get("tool_id") if not plan else None)), _model_evidence({"models": target})[0],
                    _label(item.get("extraction_variant_id")), _label(item.get("text_revision")),
                    json.dumps(steps), plan, ordinal))

            scope = _obj(run.get("scope"))
            direct = scope.get("file_id") if scope.get("scope_type") == "object" else None
            if split:
                outcomes = jobs.execute("SELECT ordinal,status,data_json FROM run_items WHERE run_id=?", (rid,))
            else:
                outcomes = ((i, item.get("status"), json.dumps(item)) for i, item in enumerate(run.get("items", [])))
            for ordinal, status, payload in outcomes:
                try:
                    item = json.loads(payload)
                    if fid := _label(item.get("file_id")):
                        record(item, fid, status, ordinal)
                        if fid == direct:
                            direct = None
                except (ValueError, AttributeError):
                    warnings.add("Some file outcomes are unreadable.")
            if direct:
                record({}, direct, run.get("status"))
        except (ValueError, AttributeError, TypeError, sqlite3.ProgrammingError):
            warnings.add("Some run records are unreadable.")

    # An intake receipt can fail after the file item reached "done". This is
    # evidence of a stage outcome, not proof that the run created a vector.
    if jobs.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='run_embeddings'").fetchone():
        db.execute("CREATE INDEX run_outcome ON file_runs(run_id,file_id)")
        db.executemany("""UPDATE file_runs SET embedding_status=? WHERE run_id=? AND file_id=?""",
                       jobs.execute("""SELECT CASE WHEN failure_json IS NOT NULL THEN 'error'
                               WHEN completed_order IS NOT NULL THEN 'done' END,run_id,file_id FROM run_embeddings"""))


def _embeddings(db, root, catalog, warnings):
    for idx, model, provider, relpath, compatible in catalog.execute(
        "SELECT index_id,model,provider_id,relpath,compatible FROM semantic_indexes"
    ):
        db.execute("SAVEPOINT mapping")
        try:
            path = _local(root, relpath, "segments.mapping.jsonl")
            with path.open(encoding="utf-8") as stream:
                def records():
                    for line in stream:
                        item = json.loads(line)
                        if not isinstance(item["file_id"], str) or not item["file_id"]:
                            raise ValueError
                        yield (item["file_id"], idx, model, provider, item.get("source_extraction_id") or "",
                               item.get("source_text_representation") or "", int(bool(item.get("truncated"))))
                db.executemany("""INSERT INTO embedding_coverage VALUES (?,?,?,?,?,?,1,?)
                    ON CONFLICT DO UPDATE SET chunks=chunks+1,truncated=truncated+excluded.truncated""", records())
            readable = True
        except (ValueError, OSError, KeyError, TypeError, sqlite3.ProgrammingError, sqlite3.IntegrityError):
            db.execute("ROLLBACK TO mapping")
            warnings.add("Some index mappings are unavailable. Chunk counts exclude them.")
            readable = False
        db.execute("RELEASE mapping")
        db.execute("INSERT INTO indexes VALUES (?,?,?,?,?)", (idx, model, provider, compatible, readable))


def populate(db, root: Path):
    for name, columns in SCHEMA.items():
        db.execute(f"CREATE TABLE {name} ({columns})")
    db.executescript("""
        CREATE TABLE files(file_id TEXT PRIMARY KEY, filename TEXT, source_relpath TEXT, status TEXT, edited INTEGER, flagged TEXT, has_summary INTEGER);
        CREATE TABLE warnings(message TEXT PRIMARY KEY);
        CREATE TABLE indexes(index_id TEXT PRIMARY KEY,model TEXT,provider TEXT,compatible INTEGER,readable INTEGER);
        CREATE TABLE run_ids(id TEXT PRIMARY KEY);
        CREATE UNIQUE INDEX chunks_by_input ON embedding_coverage(file_id,index_id,input_id,representation);
        CREATE INDEX text_by_file ON text_versions(file_id,is_primary);
    """)
    warnings = set()
    try:
        with _source(root, "catalog") as catalog:
            db.executemany("""INSERT INTO text_versions(file_id,variant_id,processor,version,status,
                created_at,text_chars,text_sha256,is_primary) VALUES (?,?,?,?,?,?,?,?,?)""",
                catalog.execute("""SELECT file_id,variant_id,extractor_name,extractor_version,status,
                    created_utc,text_chars,text_sha256,is_primary FROM extraction_variants"""))
            for doc in catalog.execute("SELECT file_id,filename,source_relpath,status,extractor_name,extractor_version FROM documents"):
                db.execute("INSERT INTO files VALUES (?,?,?,?,0,'',0)", tuple(doc)[:4])
                try:
                    _text(db, root, doc)
                except (OSError, TypeError, ValueError, AttributeError, KeyError, OverflowError, sqlite3.ProgrammingError):
                    warnings.add("Some text records are unreadable. Check Records for the last catalog entry.")
            _embeddings(db, root, catalog, warnings)
    except FileNotFoundError:
        raise QueryUnavailable("No saved catalog. Add documents to this library first.") from None
    for name, reader in (("history", _products), ("jobs", _runs)):
        try:
            with _source(root, name) as source:
                reader(db, source, warnings)
        except FileNotFoundError:
            continue
        except (sqlite3.Error, OSError, ValueError):
            warnings.add(f"Could not read {name}. Its coverage may be incomplete.")
    db.executemany("INSERT OR IGNORE INTO warnings VALUES (?)", ((message,) for message in warnings))
    db.executescript("""
        CREATE INDEX products_by_file ON product_revisions(file_id,is_current,product);
        CREATE INDEX runs_by_file ON file_runs(file_id,started_at);
        CREATE INDEX run_extractions ON file_runs(file_id,extraction_id);
        UPDATE product_revisions AS p SET input_state=CASE
            WHEN f.edited THEN 'unknown'
            WHEN p.input_id='edited' THEN 'unknown'
            WHEN p.input_id IS NOT NULL AND p.input_id<>'canonical' AND p.input_id<>t.variant_id THEN 'different'
            WHEN p.input_sha256<>t.text_sha256 THEN 'different'
            WHEN p.input_sha256=t.text_sha256 THEN 'matched'
            WHEN p.input_id=t.variant_id AND p.input_id<>'canonical' THEN 'version'
            ELSE 'unknown' END
        FROM files f JOIN text_versions t ON t.file_id=f.file_id AND t.is_primary=1
        WHERE p.file_id=f.file_id;
        UPDATE text_versions AS t SET run_id=(
            SELECT CASE WHEN COUNT(DISTINCT run_id)=1 THEN MIN(run_id) END FROM file_runs r
            WHERE r.file_id=t.file_id AND r.extraction_id=t.variant_id
        ) WHERE run_id IS NULL;
        INSERT INTO document_coverage
        WITH text AS (
            SELECT file_id,count(*) n,max(CASE WHEN is_primary THEN processor END) processor,
                max(CASE WHEN is_primary THEN variant_id END) variant,
                max(CASE WHEN is_primary THEN page_ocr_count END) page_ocr_count,
                max(CASE WHEN is_primary THEN text_chars END) chars FROM text_versions GROUP BY file_id
        ), products AS (
            SELECT file_id,count(*) revisions,sum(is_current) n,
                max(CASE WHEN is_current AND product='summary' THEN coalesce(origin,'unknown') END) origin,
                max(CASE WHEN is_current AND product='summary' THEN processor END) processor,
                max(CASE WHEN is_current AND product='summary' THEN model END) model,
                sum(is_current AND origin='generated' AND NOT EXISTS
                    (SELECT 1 FROM run_ids WHERE id=run_id)) unlinked,
                sum(is_current AND input_state='different') changed
            FROM product_revisions GROUP BY file_id
        ), vectors AS (
            SELECT e.file_id,count(DISTINCT e.index_id) n,sum(e.chunks) chunks,
                sum(e.input_id NOT IN ('','edited','canonical') AND e.input_id<>t.variant) changed
            FROM embedding_coverage e LEFT JOIN text t USING(file_id) GROUP BY e.file_id
        ), runs AS (
            SELECT file_id,count(*) n,sum(status IN ('error','failed','partial') OR embedding_status='error') failures FROM file_runs GROUP BY file_id
        )
        SELECT f.file_id,f.filename,f.source_relpath,f.status,t.processor,t.variant,t.chars,ifnull(t.n,0),f.edited,
            coalesce(p.origin,CASE WHEN f.has_summary THEN 'unversioned' END),
            p.processor,p.model,ifnull(p.n,0),ifnull(p.revisions,0),ifnull(v.n,0),ifnull(v.chunks,0),
            ifnull(r.n,0),ifnull(r.failures,0),ifnull(p.unlinked,0),ifnull(p.changed,0)+ifnull(v.changed,0),f.flagged,ifnull(t.page_ocr_count,0)
        FROM files f LEFT JOIN text t USING(file_id) LEFT JOIN products p USING(file_id)
        LEFT JOIN vectors v USING(file_id) LEFT JOIN runs r USING(file_id);
        CREATE UNIQUE INDEX coverage_file ON document_coverage(file_id);
        CREATE INDEX coverage_order ON document_coverage(filename COLLATE NOCASE,file_id);
    """)
