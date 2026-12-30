"""Local queue and inspection pages. Read one snapshot, hydrate only visible receipts."""
from __future__ import annotations

from contextlib import closing
import json

from osii.domain.storage import run_records
from . import jobs, queue_view as view
from .intake_embeddings import run_with_embedding_progress
from .run_inspection import FILE_PAGE, ISSUE_PAGE, inspect_run


class Files:
    """Partition a run by step facts and embedding status, independent of the filter.

    A run may have millions of files with the same steps. One representative
    per partition suffices for stage labels, aggregate counts and retry controls.
    Actual paths, errors and timings always come from the requested ordinals.
    """

    def __init__(self, conn):
        self.conn = conn
        self.overlays = False
        self.conn.create_function("fold", 1, lambda s: (s or "").casefold(), deterministic=True)

    @property
    def source(self):
        if self.overlays:
            return """run_grid g LEFT JOIN embedding_state e
                      ON e.run_id=g.run_id AND e.file_id=g.file_id"""
        return "run_grid g"

    @property
    def code(self):
        return "g.pattern*5+coalesce(e.code,0)" if self.overlays else "g.pattern*5"

    def partition(self, run):
        key = run["id"]
        # Selections can hold the whole frozen input. Only the folder is displayed.
        selection = self.conn.execute("""SELECT json_extract(data_json,'$.source_tree')
            FROM run_fields INDEXED BY grid_source WHERE run_id=? AND name='selection'""", (key,)).fetchone()
        if selection and selection[0]:
            run["selection"] = {"source_tree": selection[0]}
        for name, raw in self.conn.execute("""SELECT name,data_json FROM run_fields
                WHERE run_id=? AND name IN ('indexing_progress','indexing_file_ids')""", (key,)):
            run[name] = json.loads(raw)
        run["items"] = []
        run = run_with_embedding_progress(run, conn=self.conn)
        index = view.embedding_sets(run)
        if any(index):
            if not self.overlays:
                self.conn.execute("""CREATE TEMP TABLE embedding_state(
                    run_id TEXT, file_id TEXT, code INTEGER, PRIMARY KEY(run_id,file_id)) WITHOUT ROWID""")
                self.overlays = True
            # Same precedence as file_stages: failed, completed, running, selected.
            for code in (0, 2, 1, 3):
                self.conn.executemany("INSERT OR IGNORE INTO embedding_state VALUES (?,?,?)",
                                      ((key, file_id, code + 1) for file_id in index[code]))
        groups = self.conn.execute(f"""SELECT {self.code} AS code_key, min(g.ordinal) AS first, count(*)
            FROM {self.source} WHERE g.run_id=? GROUP BY {'code_key' if self.overlays else 'g.pattern'}
            ORDER BY first""", (key,)).fetchall()
        run["items"] = [self.item(key, first) for _, first, _ in groups]
        if run.get("indexing_progress") and run["status"] in {"running", "pausing", "cancelling"}:
            ready = sum(size for item, (_, _, size) in zip(run["items"], groups)
                        if item.get("text_ready") and item.get("file_id"))
            progress = run["indexing_progress"]
            progress["total_documents"] = max(ready, progress.get("total_documents", 0))
        return run, {code: size for code, _, size in groups}

    def item(self, key, ordinal):
        return run_records.read_item(self.conn, key, ordinal, brief=True)


def inspect_page(key, filters, *, review=False):
    with closing(jobs._connection()) as conn:
        conn.execute("BEGIN")
        run = run_records.read_header(conn, key)
        if run is None:
            return None
        status = (jobs._latest_queue_state(key, conn) or {}).get("status")
        if run.get("workflow") == "tool":
            if review:
                return []
            run = run_records.hydrate(conn, run, view="inspection")
            return inspect_run(jobs._reconcile_terminal_queue_state(run, persist=False, conn=conn), filters, durable_status=status)
        run = jobs._reconcile_terminal_queue_state(run, persist=False, conn=conn)
        files = Files(conn)
        run, counts = files.partition(run)
        tail = run_records.log_page(conn, key, 1)
        run.update(logs=tail["logs"], _log_count=tail["total"])
        index = view.embedding_sets(run)
        configured = view.requested_stages(run)
        failed = set()
        ranks = []
        for item, code in zip(run["items"], counts):
            stages = view.file_stages(run, item, index, configured)
            state = view.file_status(run, item, stages)
            if item.get("error") or state in {"error", "partial"} or item.get("file_id") in index[0]:
                failed.add(code)
            requeue = bool(item.get("path") and (code in failed or run["status"] == "error" and state == "blocked"))
            ranks.append((code, view.ranks.get(state, len(view.ORDER)), code in failed, requeue))
        conn.execute("CREATE TEMP TABLE ranks(code INTEGER PRIMARY KEY, rank INTEGER, failed INTEGER, requeue INTEGER)")
        conn.executemany("INSERT INTO ranks VALUES(?,?,?,?)", ranks)
        base = f"FROM {files.source} JOIN ranks r ON r.code={files.code} WHERE g.run_id=?"
        if review:
            # One extra row lets Intake enforce its existing 10,000-file limit.
            return [{"path": path, "display": name} for path, name in conn.execute(
                f"""SELECT coalesce(g.original,g.location),g.name {base} AND r.requeue
                    GROUP BY coalesce(g.original,g.location) ORDER BY min(g.ordinal) LIMIT 10001""", (key,))]
        issues = [files.item(key, row[0]) for row in conn.execute(
            f"SELECT g.ordinal {base} AND r.failed ORDER BY g.ordinal LIMIT ? OFFSET ?",
            (key, ISSUE_PAGE, filters.issue_offset))] if failed else []
        where = base + (" AND r.failed" if filters.failed_only else "")
        params = [key]
        needle = filters.query.strip().casefold()
        if needle:
            where += """ AND (instr(fold(g.location),?2) OR instr(fold(g.original),?2)
                         OR instr(fold(coalesce(g.display,g.name)),?2) OR instr(fold(g.file_id),?2))"""
            params.append(needle)
            matched = conn.execute(f"SELECT count(*) {where}", params).fetchone()[0]
        else:
            matched = sum(counts[i] for i in failed) if filters.failed_only else sum(counts.values())
        order = {"file": "fold(g.name)", "status": "r.rank", "input": "g.ordinal"}[filters.sort]
        direction = "DESC" if filters.descending else "ASC"
        items = [files.item(key, row[0]) for row in conn.execute(
            f"SELECT g.ordinal {where} ORDER BY {order} {direction}, g.ordinal LIMIT ? OFFSET ?",
            (*params, FILE_PAGE, filters.offset))]
        missing = []
        if index[0]:
            missing = [row[0] for row in conn.execute("""
                SELECT file_id FROM embedding_state WHERE run_id=? AND code=1
                EXCEPT SELECT file_id FROM run_grid WHERE run_id=?""", (key, key))]
        result = inspect_run(run, filters, durable_status=status,
                             page=(counts.values(), matched, items, issues, missing))
        return {**result, "sortable": True}



def queue_page(filters, lookup, source):
    with closing(jobs._connection()) as conn:
        conn.execute("BEGIN")
        return _queue(conn, filters, lookup, source)


def _queue(conn, filters, lookup, source):
    files = Files(conn)
    templates = {}
    extras = []
    active = busy = 0
    needle = filters.query.strip().casefold()
    scan_job = None
    counts = dict.fromkeys(("all", "active", "paused", "failed", "completed", "cancelled", "skipped"), 0)
    conn.execute("""CREATE TEMP TABLE classes(
        code INTEGER PRIMARY KEY, run_id TEXT, created TEXT, finished TEXT, started TEXT,
        process TEXT, rank, status TEXT, bucket TEXT, active INTEGER, search INTEGER, synthetic INTEGER)""")

    sizes = []

    def register(row, code, run, synthetic=False, count=1):
        status, bucket = view.disposition_for(row, filters.stage)
        sizes.append((bucket, status == "paused", count))
        always = not needle or view._matches({**row, "target": "", "location": ""}, needle)
        conn.execute("INSERT INTO classes VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (
            code, row["run_id"], row["created_at"], run.get("finished_at"), run.get("started_at"),
            row.get("tool_id") or row["tool"], view.sort_key(row, filters.sort)[0], status, bucket,
            row["run_status"] in view.ACTIVE, not always, synthetic))

    # Finish the header cursor before creating any temporary embedding tables.
    for header, durable in list(jobs.queue_headers(conn)):
        active += header["status"] in view.ACTIVE
        busy += header["status"] in view.BUSY
        run, groups = files.partition(header)
        codes = list(groups) if not run.get("scope") else []
        index = view.embedding_sets(run)
        configured = view.requested_stages(run)
        synthetic = run.get("tool_label") in {"Full index rebuild", "Embed selected files"}
        file_count = sum(groups.values())
        for i, row in enumerate(view._rows(run, durable, lookup, stage_retries=True)):
            if codes:
                row["file_count"] = file_count
            if source and "scan" in row["stages"] and row["location"] == source:
                if scan_job is None or (row["run_status"] in view.ACTIVE, row["updated_at"]) > (
                    scan_job["run_status"] in view.ACTIVE, scan_job["updated_at"]
                ):
                    scan_job = {k: row[k] for k in ("run_id", "run_status", "updated_at", "file_count", "controls")}
                    scan_job["folders"] = run["scan"].get("folders", 0)
            if filters.kind not in ("all", row["kind"]):
                continue
            if filters.stage != "all" and filters.stage not in row["stages"]:
                continue
            if i < len(codes):
                code = codes[i]
                register(row, code, run, synthetic, groups[code])
                templates[code] = (run, row, index, configured, synthetic)
            elif not needle or view._matches(row, needle):
                extras.append(row)

    # Scope summaries have no file ordinal. Union them with the matching file
    # keys before sorting, so every page includes the right cross-run order.
    conn.execute("CREATE TEMP TABLE scopes(code INTEGER PRIMARY KEY, uid TEXT, stamp TEXT, target TEXT)")
    other = list(view._visible_rows(extras, filters.view, filters.group))
    for i, row in enumerate(other, 1):
        register(row, -i, {})
        conn.execute("INSERT INTO scopes VALUES (?,?,?,?)", (-i, row["id"], row["updated_at"], row["target"].casefold()))

    restrict = ""
    params = {}
    if needle:
        restrict = """WHERE (NOT c.search OR instr(fold(g.name),:needle)
                    OR (NOT c.synthetic AND instr(fold(g.location),:needle)))"""
        params["needle"] = needle

    candidates = f"""SELECT c.code,g.ordinal,c.run_id || ':' || g.ordinal AS uid,
        coalesce(g.finished,c.finished,g.started,c.started,c.created) AS stamp,
        g.name AS target, c.created, c.process, c.active, g.identity
        FROM {files.source} JOIN classes c ON c.code={files.code} {restrict}"""
    visible = "SELECT code,ordinal,uid,stamp,target,1 AS attempts FROM candidates"
    if filters.view == "current" and not filters.group and templates:
        # One repeated file must not force a window sort over the entire library.
        # Rank just the repeated originals. Active attempts always stay separate.
        conn.execute("""CREATE TEMP TABLE repeated(
            code INTEGER, ordinal INTEGER, attempts INTEGER, PRIMARY KEY(code,ordinal)) WITHOUT ROWID""")
        conn.execute(f"""INSERT INTO repeated
            SELECT code,ordinal,CASE WHEN row_number() OVER w=1 THEN count(*) OVER w ELSE 0 END
            FROM ({candidates}) WHERE NOT active AND identity IN (
                SELECT identity FROM run_grid GROUP BY identity HAVING count(*)>1
            ) WINDOW w AS (PARTITION BY identity,process ORDER BY created DESC,uid DESC
                           ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)""", params)
        if conn.execute("SELECT 1 FROM repeated LIMIT 1").fetchone():
            visible = """SELECT code,ordinal,uid,stamp,target,coalesce(attempts,1) AS attempts
                         FROM candidates LEFT JOIN repeated USING(code,ordinal) WHERE coalesce(attempts,1)>0"""
            sizes.extend(conn.execute("""SELECT bucket,status='paused',-count(*) FROM repeated
                JOIN classes USING(code) WHERE attempts=0 GROUP BY bucket,status='paused'"""))

    def materialize(code, ordinal):
        if code < 0:
            return other[-code - 1]
        run, template, index, configured, synthetic = templates[code]
        return view.file_row(run, template, ordinal, files.item(run["id"], ordinal), index, configured, synthetic)

    if filters.group:
        conn.create_function("in_group", 2, lambda code, i: view._group_id(materialize(code, i)) == filters.group)
        visible += """ WHERE NOT active AND identity IN (SELECT identity FROM run_grid
                       GROUP BY identity HAVING count(*)>1) AND in_group(code,ordinal)"""
    base = f"""WITH candidates AS ({candidates}), rows AS (
        {visible} UNION ALL SELECT code,NULL,uid,stamp,target,1 FROM scopes
        )"""
    query = "FROM rows JOIN classes USING(code)"
    total = 0
    if filters.group or needle:
        sizes = conn.execute(f"{base} SELECT bucket,status='paused',count(*) {query} GROUP BY bucket,status='paused'", params)
    for bucket, paused, n in sizes:
        counts["all"] += n
        counts[bucket] += n
        if paused:
            counts["paused"] += n
        if filters.disposition in ("all", bucket) or (paused and filters.disposition == "paused"):
            total += n
    if filters.disposition == "paused":
        query += " WHERE status='paused'"
    elif filters.disposition != "all":
        query += " WHERE bucket=:bucket"
        params["bucket"] = filters.disposition
    order = {"target": "fold(target)", "updated": "stamp"}.get(filters.sort, "rank")
    direction = "DESC" if filters.descending or filters.sort == "work" else "ASC"
    rows = []
    if total:
        for code, ordinal, attempts in conn.execute(
                f"""{base} SELECT code,ordinal,attempts {query}
                    ORDER BY {order} {direction},stamp {direction},uid {direction} LIMIT :size OFFSET :start""",
                {**params, "size": filters.limit, "start": filters.offset}):
            row = materialize(code, ordinal)
            if attempts > 1:
                row.update(attempts=attempts, group=view._group_id(row))
            rows.append(row)
    result = dict(rows=rows, total=total, active_runs=active, busy_runs=busy, counts=counts)
    if source:
        result["scan_job"] = scan_job
    return result
