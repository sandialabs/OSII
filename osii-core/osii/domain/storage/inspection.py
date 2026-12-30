"""Documents, Lineage and SQL share the same library-scoped inspection snapshot."""

from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic

from .database_query import QueryRejected, QueryUnavailable
from .inspection_sources import populate


class Snapshot:
    def __init__(self, root):
        self.temp = TemporaryDirectory(prefix="osii-inspection-")
        self.path = Path(self.temp.name) / "snapshot.sqlite3"
        self.as_of = datetime.now(UTC).isoformat()
        try:
            with closing(sqlite3.connect(self.path)) as db:
                populate(db, root)
                db.commit()
                self.warnings = [row[0] for row in db.execute("SELECT message FROM warnings")]
        except (OSError, sqlite3.Error, ValueError, RuntimeError):
            raise QueryUnavailable("Could not inspect this library. Check the catalog and retry.") from None
        self.uri = self.path.as_uri() + "?mode=ro&immutable=1"
        self.built = monotonic()

    @contextmanager
    def open(self):
        with closing(sqlite3.connect(self.uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            yield db


# Hold a reference for each reader until its connection closes (also on Windows).
# Bound concurrent builds and keep at most two idle snapshots.
_cache: dict[Path, Snapshot] = {}
_lock = Lock()


def snapshot(root: Path, *, refresh=False):
    root = root.resolve()
    with _lock:
        current = _cache.get(root)
        if refresh or not current or monotonic() - current.built > 300:
            current = Snapshot(root)
            _cache[root] = current
            if len(_cache) > 2:
                del _cache[min(_cache, key=lambda key: _cache[key].built)]
        return current


def _rows(db, sql, args=()):
    return [dict(row) for row in db.execute(sql, args)]


FILTERS = {
    "no_text": "edited=0 AND (primary_id IS NULL OR text_chars=0)",
    "alternatives": "text_versions>1",
    "no_summary": "summary_origin IS NULL",
    "excerpt": "summary_origin='generated' AND summary_processor IN ('firstN','local.extractive-preview')",
    "metadata_review": "instr(flagged,'document_metadata')>0",
    "protected": "summary_origin='human'",
    "missing_run": "unlinked>0",
    "changed": "changed_inputs>0 OR flagged<>''",
    "failed": "failures>0",
    "no_index": "indexes=0",
}
QUICK_FILTERS = ("no_text", "no_summary", "excerpt", "no_index", "changed", "metadata_review")
SORTS = {"filename", "extractor", "text_versions", "summary_processor", "products", "revisions",
         "indexes", "chunks", "runs", "failures"}
PAGE = 50
MAX_SELECTION = 10000


def documents(source, *, search="", state="", method="", index="", sort="filename",
              desc=False, offset=0, selection=None):
    presence, _, product = state.partition(":")
    by_product = bool(product and presence in {"with", "without"})
    if (state and state not in FILTERS and not by_product) or sort not in SORTS:
        raise QueryRejected("Choose a listed filter and sort column.")
    where = ["1"]
    args = []
    if term := search.strip():
        where.append("(instr(lower(source_relpath),lower(?)) OR instr(file_id,?) OR instr(lower(filename),lower(?)))")
        args.extend([term] * 3)
    if method:
        where.append("""(extractor=? OR file_id IN (SELECT file_id FROM product_revisions
                      WHERE is_current AND (processor=? OR model=?)))""")
        args.extend([method] * 3)
    if index:
        where.append("file_id NOT IN (SELECT file_id FROM embedding_coverage WHERE index_id=? AND file_id IS NOT NULL)")
        args.append(index)
    # Quick filters count the entire search, independently of the chosen status or page.
    base = " FROM document_coverage WHERE " + " AND ".join(where)
    base_args = tuple(args)
    clause = base
    if by_product:
        condition = "IN" if presence == "with" else "NOT IN"
        clause += f" AND file_id {condition} (SELECT file_id FROM product_revisions WHERE is_current AND product=?)"
        args.append(product)
    elif state:
        clause += " AND (" + FILTERS[state] + ")"
    order = f" ORDER BY {sort} COLLATE NOCASE {'DESC' if desc else 'ASC'},file_id"
    with source.open() as db:
        indexes = _rows(db, "SELECT * FROM indexes ORDER BY model,provider")
        if index and not any(row["index_id"] == index and row["readable"] for row in indexes):
            raise QueryRejected("Select a readable index.")
        if state == "no_index" and any(not row["readable"] for row in indexes):
            raise QueryRejected("Some mappings could not be read. Select a readable index instead.")
        overview = {}
        if offset == 0 and selection is None:
            kinds = [key for key in QUICK_FILTERS if key != "no_index" or all(i["readable"] for i in indexes)]
            aggregates = ", ".join(f"count(*) FILTER (WHERE {FILTERS[k]}) AS {k}" for k in kinds)
            overview = dict(db.execute("SELECT count(*) AS total, " + aggregates + base,
                                       base_args).fetchone())
        total = overview.get(state or "total")
        if total is None:
            total = db.execute("SELECT COUNT(*)" + clause, args).fetchone()[0]
        if selection is not None:
            if selection != source.as_of:
                raise QueryRejected("The snapshot changed. Refresh and review the file count.")
            if total > MAX_SELECTION:
                raise QueryRejected("Narrow the filters to select up to 10,000 files.")
            return {"file_ids": [r[0] for r in db.execute("SELECT file_id" + clause + order, args)]}
        rows = _rows(db, "SELECT *" + clause + order + " LIMIT ? OFFSET ?", [*args, PAGE, offset])
        if rows:
            alternates = {row["file_id"]: [] for row in rows}
            marks = ",".join("?" for _ in rows)
            for fid, processor in db.execute(f"""SELECT DISTINCT file_id,processor FROM text_versions
                    WHERE file_id IN ({marks}) AND NOT is_primary AND status='done' AND text_chars>0
                    AND processor IS NOT NULL ORDER BY processor""", tuple(alternates)):
                alternates[fid].append(processor)
            for row in rows:
                row["alternate_readers"] = alternates[row["file_id"]]
        methods = [r[0] for r in db.execute("""SELECT DISTINCT extractor FROM document_coverage WHERE extractor IS NOT NULL
            UNION SELECT processor FROM product_revisions WHERE is_current AND processor IS NOT NULL
            UNION SELECT model FROM product_revisions WHERE is_current AND model IS NOT NULL ORDER BY 1""")]
        kinds = [r[0] for r in db.execute("SELECT DISTINCT product FROM product_revisions WHERE is_current ORDER BY product")]
        return {"rows": rows, "total": total, "overview": overview, "methods": methods, "indexes": indexes, "products": kinds,
                "next": offset + PAGE if offset + PAGE < total else None, "selection_limit": MAX_SELECTION,
                "previous": max(0, offset - PAGE) if offset else None,
                "as_of": source.as_of, "warnings": source.warnings}


def lineage(source, file_id):
    with source.open() as db:
        doc = db.execute("SELECT * FROM document_coverage WHERE file_id=?", (file_id,)).fetchone()
        if not doc:
            raise QueryRejected("This file is absent from the current snapshot. Refresh Documents or check the library.")
        def linked(table, order):
            return _rows(db, f"""SELECT *,EXISTS(SELECT 1 FROM run_ids WHERE id=run_id) AS linked
                FROM {table} WHERE file_id=? ORDER BY {order}""", (file_id,))

        return {
            "document": dict(doc), "as_of": source.as_of, "warnings": source.warnings,
            "text": linked("text_versions", "is_primary DESC,created_at DESC"),
            "products": linked("product_revisions", "path,is_current DESC,created_at DESC"),
            "runs": _rows(db, "SELECT * FROM file_runs WHERE file_id=? ORDER BY started_at DESC", (file_id,)),
            "embeddings": _rows(db, """SELECT i.*, e.input_id, e.representation, e.chunks, e.truncated
                FROM indexes i LEFT JOIN embedding_coverage e ON e.index_id=i.index_id AND e.file_id=?
                ORDER BY i.model,i.provider""", (file_id,)),
        }
