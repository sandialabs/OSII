"""Library-local file plans. Membership freezes once. Preview, trial and remainder share it."""

from collections import Counter
from contextlib import closing, contextmanager
import json
from pathlib import Path
import uuid

from osii.domain.artifacts.products import validate_scope
from osii.domain.processing import jobs
from osii.domain.processing.file_methods import resolve_method
from osii.domain.processing.file_products import inspect_safely
from osii.domain.scopes import sources
from osii.domain.storage import run_records

PAGE = 400
STATES = {
    "missing": ("missing",), "refresh": ("missing", "stale"),
    "different": ("missing", "stale", "different"),
    "all": ("missing", "stale", "different", "current"),
}


@contextmanager
def database(root):
    with jobs.using_job_store(root):
        if not (root / "state" / "jobs.sqlite3").exists():
            jobs.configure_job_store(root)
        with closing(jobs._connection()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS processing_plans(
                  id TEXT PRIMARY KEY, created TEXT NOT NULL, spec TEXT NOT NULL,
                  trial TEXT, remainder TEXT, mode TEXT, sample_count INTEGER DEFAULT 0,
                  counts TEXT, previous TEXT);
                CREATE TABLE IF NOT EXISTS processing_files(
                  plan TEXT REFERENCES processing_plans(id) ON DELETE CASCADE,
                  ordinal INTEGER NOT NULL, file_id TEXT NOT NULL, path TEXT NOT NULL, state TEXT, stamp TEXT, previous TEXT,
                  PRIMARY KEY(plan,ordinal)) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS processing_pending ON processing_files(plan,state);
            """)
            yield db


def _get(db, pid):
    row = db.execute("SELECT * FROM processing_plans WHERE id=?", (pid,)).fetchone()
    if not row:
        raise ValueError("This plan is unavailable in the current library.")
    return dict(row) | {"spec": json.loads(row["spec"])}


def _documents(root, scope, file_ids, folder):
    conditions, params = [sources.DOCUMENT], []
    with sources.catalog(root) as catalog:
        if file_ids is not None:
            if not file_ids:
                raise ValueError("Select at least one saved file.")
            catalog.execute("CREATE TEMP TABLE chosen(id TEXT PRIMARY KEY)")
            catalog.executemany("INSERT OR IGNORE INTO chosen VALUES (?)", ((fid,) for fid in file_ids))
            conditions.append("file_id IN (SELECT id FROM chosen)")
        if folder is not None:
            path = folder.strip("/")
            if not path or any(s in ("", ".", "..") for s in path.split("/")):
                raise ValueError("Choose a library folder.")
            prefix = path + "/"
            conditions.append("substr(source_relpath,1,?)=?")
            params.extend([len(prefix), prefix])
        if scope["scope_type"] == "collection":
            conditions.append("file_id IN (SELECT file_id FROM collection_documents WHERE collection_id=?)")
            params.append(scope["collection_id"])
        elif scope["scope_type"] == "object":
            conditions.append("file_id=?")
            params.append(scope["file_id"])
        elif scope["scope_type"] == "folder":
            row = catalog.execute("SELECT path FROM folders WHERE folder_id=?", (scope["folder_id"],)).fetchone()
            if not row or not row[0]:
                raise ValueError("Choose a library folder.")
            clause, args = sources.folder_clause(root, row[0])
            conditions.append(clause)
            params.extend(args)
        for fid, path in catalog.execute("SELECT file_id,source_relpath FROM documents WHERE "
                                        + " AND ".join(conditions) + " ORDER BY source_relpath,file_id", params):
            if fid and path and not any(c in fid for c in ("/", "\\", "\0")) and fid not in (".", ".."):
                yield fid, path


def create(root, request, origins):
    method = resolve_method(request.method)
    spec, _ = method.resolve(root, request.bindings)
    if "selection" in request.scope:
        raise ValueError("Supply file IDs for a selection.")
    scope = validate_scope(request.scope)
    spec.update(scope=scope, label_source=request.label, origins=origins,
                capabilities=method.descriptor.get("capabilities") or {})
    pid = uuid.uuid4().hex
    with database(root) as db:
        db.execute("""DELETE FROM processing_plans WHERE trial IS NULL AND remainder IS NULL
                      AND julianday(created)<julianday('now','-1 day')""")
        db.execute("INSERT INTO processing_plans(id,created,spec) VALUES(?,?,?)",
                   (pid, jobs._now(), json.dumps(spec)))
        rows = _documents(root, scope, request.file_ids, request.folder)
        db.executemany("INSERT INTO processing_files(plan,ordinal,file_id,path) VALUES(?,?,?,?)",
                       ((pid, i, fid, path) for i, (fid, path) in enumerate(rows)))
        count = db.execute("SELECT count(*) FROM processing_files WHERE plan=?", (pid,)).fetchone()[0]
        if not count:
            raise ValueError("No processed files found here. Add files through Intake first.")
        if request.file_ids is not None and count != len(set(request.file_ids)):
            raise ValueError("The selection changed. Review the files again.")
        db.execute("UPDATE processing_plans SET counts=? WHERE id=?", (json.dumps({"pending": count}), pid))
    return prepare(root, pid)


def prepare(root, pid):
    # Release database locks for sidecar I/O. Each call advances a bounded page.
    with database(root) as db:
        spec = _get(db, pid)["spec"]
        batch = db.execute("SELECT ordinal,file_id,path FROM processing_files WHERE plan=? AND state IS NULL LIMIT ?",
                           (pid, PAGE)).fetchall()
        updates = []
        for ordinal, fid, path in batch:
            row = inspect_safely(root, fid, path, spec, spec["capabilities"])
            updates.append((row["state"], row.get("stamp"), row.get("previous"), pid, ordinal))
        if updates:
            db.execute("BEGIN IMMEDIATE")
            counts = Counter(json.loads(_get(db, pid)["counts"]))
            # Concurrent reviews always take the same leading page. Only charge it once.
            written = db.executemany("""UPDATE processing_files SET state=?,stamp=?,previous=?
                                        WHERE plan=? AND ordinal=? AND state IS NULL""", updates).rowcount
            if written:
                if written != len(updates):
                    raise ValueError("The review changed. Refresh and retry.")
                counts.update(row[0] for row in updates)
                counts["pending"] -= written
                previous = []
                if not counts["pending"]:
                    del counts["pending"]
                    previous = [list(row) for row in db.execute("""
                        SELECT previous,count(*) FROM processing_files WHERE plan=? AND previous IS NOT NULL
                        GROUP BY previous ORDER BY count(*) DESC LIMIT 5""", (pid,))]
                db.execute("UPDATE processing_plans SET counts=?,previous=? WHERE id=?",
                           (json.dumps(counts), json.dumps(previous), pid))
    return status(root, pid)


def _run(db, key):
    if not key:
        return None
    run = run_records.read_header(db, key)
    if run is None:
        raise ValueError("The associated run was removed.")
    run = jobs._reconcile_terminal_queue_state(run, persist=False, conn=db)
    failed = db.execute("SELECT count(*) FROM run_items WHERE run_id=? AND status='error'", (key,)).fetchone()[0]
    examples = []
    for (raw,) in db.execute("SELECT data_json FROM run_items WHERE run_id=? ORDER BY ordinal LIMIT 5", (key,)):
        item = json.loads(raw)
        examples.append({k: item.get(k) for k in ("display", "file_id", "status", "before", "after",
                                                  "previous", "note", "error")})
    return {k: run.get(k) for k in ("id", "status", "total", "completed", "error")} | {
        "failed": failed, "examples": examples}


def status(root, pid):
    with database(root) as db:
        db.execute("BEGIN")
        plan = _get(db, pid)
        spec = plan["spec"]
        counts = json.loads(plan["counts"])
        previous = json.loads(plan["previous"] or "[]")
        samples = {}
        if not plan["mode"] and not counts.get("pending"):
            # At most 20 paths for all modes. Use the state index even on sparse plans.
            candidates = {state: list(db.execute(
                "SELECT ordinal,path FROM processing_files WHERE plan=? AND state=? ORDER BY ordinal LIMIT 5",
                (pid, state))) for state in STATES["all"]}
            for mode, states in STATES.items():
                first = sorted((i, p) for state in states for i, p in candidates[state])[:5]
                samples[mode] = [p for _, p in first]
        return {"id": pid, "created": plan["created"], "mode": plan["mode"], "samples": samples,
                "method": spec["method"], "title": spec["label"], "source": spec["label_source"],
                "targets": spec["targets"], "kind": spec["kind"], "output": spec["output"],
                "counts": counts, "previous": previous,
                "trial": _run(db, plan["trial"]), "remainder": _run(db, plan["remainder"])}


def recent(root):
    with database(root) as db:
        return [dict(r) for r in db.execute("""SELECT id,trial,remainder,created,
            json_extract(spec,'$.label') AS title,json_extract(spec,'$.label_source') AS source
            FROM processing_plans WHERE trial IS NOT NULL OR remainder IS NOT NULL
            ORDER BY (trial IS NOT NULL AND remainder IS NULL) DESC,created DESC LIMIT 20""")]


def _items(rows, spec):
    for fid, path, stamp, previous in rows:
        yield {"file_id": fid, "display": Path(path).name, "source_relpath": path,
               "stamp": stamp, "previous": previous, "status": "pending",
               spec["kind"]: spec["method"], "steps": {}}


def queue(root, pid, mode, trial):
    with database(root) as db:
        plan = _get(db, pid)
        spec = plan["spec"]
        if plan["remainder"] or trial and plan["trial"]:
            return
        current, _ = resolve_method(spec["method"]).resolve(root, spec["bindings"])
        if current["fingerprint"] != spec["fingerprint"]:
            raise ValueError("The processor or model changed. Review a new plan.")
        db.execute("BEGIN IMMEDIATE")
        plan = _get(db, pid)
        if plan["mode"] and plan["mode"] != mode:
            raise ValueError("The trial selection is fixed. Start a new plan to change it.")
        # Both endpoints are idempotent, including after a lost HTTP response.
        if plan["remainder"] or trial and plan["trial"]:
            return
        if plan["trial"] and run_records.read_header(db, plan["trial"])["status"] != "done":
            raise ValueError("Finish the sample before continuing.")
        if db.execute("SELECT 1 FROM processing_files WHERE plan=? AND state IS NULL LIMIT 1", (pid,)).fetchone():
            raise ValueError("Finish reviewing eligibility first.")
        where = "plan=? AND state IN (SELECT value FROM json_each(?))"
        params = (pid, json.dumps(STATES[mode]))
        offset = plan["sample_count"]
        total = db.execute("SELECT count(*) FROM processing_files WHERE " + where, params).fetchone()[0] - offset
        count = min(5, total) if trial else total
        if not count:
            raise ValueError("No matching files remain.")
        key, now = uuid.uuid4().hex, jobs._now()
        label = spec["label"] + (" · Sample" if trial else "")
        operation = {"extractor": "extract", "synthesizer": "synthesize", "enricher": "enrich"}[spec["kind"]]
        run = {"id": key, "workflow": "library", "processing_plan_id": pid, "status": "queued",
               "control_state": "running", "completed": 0, "total": count, "created_at": now,
               "tool_id": spec["method"], "tool_label": label, "operations": {operation: True},
               "processing_source": spec["label_source"], "operation": spec["operation"],
               "scope": spec["scope"], "model_targets": spec["targets"], "model_bindings": spec["bindings"],
               "selection": {"label": spec["label_source"], "count": count, "mode": mode}}
        if operation == "enrich":
            run["enricher_operation"] = spec["operation"]
        run_records.write(db, run, now)
        rows = db.execute("SELECT file_id,path,stamp,previous FROM processing_files WHERE "
                          + where + " ORDER BY ordinal LIMIT ? OFFSET ?", (*params, count, offset))
        run_records.insert_items(db, key, _items(rows, spec))
        run_records.enqueue(db, uuid.uuid4().hex, key,
                            {"job_kind": "processing_options", "osii_store": str(root), "spec": spec}, now)
        if trial:
            db.execute("UPDATE processing_plans SET trial=?,mode=?,sample_count=? WHERE id=?", (key, mode, count, pid))
        else:
            db.execute("UPDATE processing_plans SET remainder=?,mode=? WHERE id=?", (key, mode, pid))
        # The durable run now owns its rows, including failed files on retry.
        if not trial or total == count:
            db.execute("DELETE FROM processing_files WHERE plan=?", (pid,))
