"""Read individual library records by a declared key. No caller-supplied SQL or paths."""

from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import sqlite3
import time

from .database_query import DatabaseExplorer, QueryRejected, QueryUnavailable, RELATIONS
from ..processing.scan_inventory import inventory_path


@dataclass(frozen=True)
class Table:
    label: str
    key: str
    title: str
    hint: str
    fields: str
    filters: str = ""


CATALOG = {
    "documents": Table("Files", "file_id", "filename", "source_relpath",
        "file_id source_relpath filename mime suffix size_bytes mtime_utc sha256 status extractor_name extractor_version updated_utc"),
    "folders": Table("Folders", "folder_id", "path", "folder_id", "folder_id path parent_path indexed_utc"),
    "collections": Table("Collections", "id", "name", "id", "id name description kind color created_utc updated_utc"),
    "catalog_meta": Table("Library catalog", "key", "key", "value", "key value"),
    "extraction_variants": Table("Text versions", "file_id variant_id", "extractor_name", "variant_id",
        "file_id variant_id extractor_name extractor_version status created_utc text_sha256 text_chars manifest_records is_primary relpath"),
    "collection_documents": Table("Collection members", "collection_id file_id", "file_id", "collection_id",
        "collection_id file_id created_utc"),
    "artifacts": Table("Artifacts", "scope_type scope_id relpath", "relpath", "kind",
        "scope_type scope_id kind relpath metadata_relpath"),
    "semantic_indexes": Table("Search indexes", "index_id", "model", "provider_id",
        "index_id provider_id endpoint_type model model_digest dimensions normalized semantic chunking_json relpath created_utc compatible"),
    "product_history": Table("Product history", "path", "path", "directory", "path directory active manifest"),
}

SCAN = {
    "files": Table("Scanned files", "id", "name", "suffix", "id folder name suffix bytes modified_ms created_ms seen", "folder"),
    "folders": Table("Scanned folders", "id", "path", "state", "id path state error"),
}

POSTGRES = {
    "documents": Table("Files", "file_id", "filename", "source_relpath", RELATIONS["documents"]),
    "collections": Table("Collections", "id", "name", "id", RELATIONS["collections"]),
    "datasets": Table("Library", "id", "id", "revision", RELATIONS["datasets"]),
    "extractions": Table("Extractions", "id", "id", "file_id", RELATIONS["extractions"], "file_id"),
    "chunks": Table("Chunks", "chunk_id", "chunk_id", "file_id", RELATIONS["chunks"], "file_id"),
    "artifacts": Table("Artifacts", "id", "kind", "file_id", RELATIONS["artifacts"], "file_id"),
    "scope_products": Table("Scope products", "id", "filename", "scope_id", RELATIONS["scope_products"], "scope_id scope_type"),
    "scope_revisions": Table("Product revisions", "id", "id", "product_id", RELATIONS["scope_revisions"], "product_id"),
}

PAGE_SIZE = 30
PART_SIZE = 65_536


class RecordViewer:
    def __init__(self, root: Path, postgres: DatabaseExplorer | None = None, scan: str | None = None):
        self.root = root
        self.scan = scan
        self.postgres = None if scan else postgres
        self.tables = SCAN if scan else POSTGRES if postgres else CATALOG

    def _path(self, table: str) -> Path:
        if self.scan:
            return inventory_path(self.root, self.scan)
        name = "history" if table == "product_history" else "catalog"
        return self.root / "state" / f"{name}.sqlite3"

    def sources(self) -> dict:
        return {
            "backend": "scan" if self.scan else "postgres" if self.postgres else "sidecar",
            "tables": [
                {"name": name, "label": table.label, "key": table.key.split(),
                 "source": "PostgreSQL" if self.postgres else self._path(name).relative_to(self.root).as_posix()}
                for name, table in self.tables.items()
                if self.postgres or self._path(name).is_file()
            ],
        }

    @contextmanager
    def _reader(self, name: str, columns: list[str]):
        if self.postgres:
            from sqlalchemy import text

            with self.postgres.record_reader(name, columns) as (conn, relation):
                def query(sql, values):
                    return conn.execute(text(sql), values).mappings().all()

                yield relation, query
            return

        path = self._path(name)
        if not path.is_file() or not path.resolve().is_relative_to(self.root.resolve()):
            raise QueryUnavailable("The selected library database is unavailable.")
        try:
            with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.25)) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA query_only=ON")
                db.execute("PRAGMA trusted_schema=OFF")
                deadline = time.monotonic() + 2
                db.set_progress_handler(lambda: time.monotonic() > deadline, 2000)
                db.execute("BEGIN")
                if not db.execute("SELECT 1 FROM pragma_table_list WHERE schema='main' AND name=? AND type='table'",
                                  (name,)).fetchone():
                    raise QueryUnavailable("This library does not have the requested table.")
                db.create_function("record_version", 1, lambda value: sha256(value.encode()).hexdigest())

                def query(sql, values):
                    return db.execute(sql, values).fetchall()

                yield f'main."{name}"', query
        except sqlite3.Error:
            raise QueryUnavailable("Could not read this table. Retry or narrow the search.") from None

    def _table(self, name: str) -> Table:
        if name not in self.tables:
            raise QueryRejected("Choose an available library table.")
        return self.tables[name]

    @staticmethod
    def _where(filters, allowed, values):
        clauses = []
        for i, (key, value) in enumerate(filters.items()):
            if key not in allowed:
                raise QueryRejected("Unknown record key.")
            clauses.append(f't."{key}" = :k{i}')
            values[f"k{i}"] = value
        return clauses

    @staticmethod
    def _history_scope(filters, values):
        # Product keys are relative to the sidecar. Match a full directory boundary,
        # including the dot before the family in folder-<id>.syntheses.
        kind, identity = filters.pop("scope_type"), filters.pop("scope_id", "")
        if kind == "root" and identity == "root":
            return "(path = 'root.synth.txt' OR instr(path, 'syntheses/') = 1 OR instr(path, 'enrichments/') = 1)"
        prefixes = {
            "object": f"objects/{identity}/",
            "collection": f"collections/{identity}/",
            "folder": f"folders/folder-{identity}.",
        }
        if not identity or kind not in prefixes:
            raise QueryRejected("Unknown product scope.")
        values["prefix"] = prefixes[kind]
        return "instr(path, :prefix) = 1"

    def rows(self, name: str, *, search: str = "", filters=None, offset: int = 0):
        table = self._table(name)
        keys = table.key.split()
        columns = list(dict.fromkeys([*keys, table.title, table.hint]))
        values = {"limit": PAGE_SIZE + 1, "offset": offset}
        filters = dict(filters or {})
        clauses = []
        if name == "product_history" and "scope_type" in filters:
            clauses.append(self._history_scope(filters, values))
        clauses.extend(self._where(filters, keys + table.filters.split(), values))
        if search:
            # A literal substring search. Wildcards, quotes and percent signs are data.
            fn = "strpos" if self.postgres else "instr"
            values["q"] = search
            clauses.append("(" + " OR ".join(
                f'{fn}(lower(CAST(t."{col}" AS TEXT)),lower(:q)) > 0' for col in columns
            ) + ")")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        order = ", ".join(f't."{col}"' for col in keys)
        if not self.scan and name in {"documents", "folders", "collections"}:
            order = f'lower(t."{table.title}"), {order}'
        select = ", ".join(f't."{col}"' for col in columns)
        with self._reader(name, table.fields.split()) as (relation, query):
            records = query(f"SELECT {select} FROM {relation} t{where} ORDER BY {order} LIMIT :limit OFFSET :offset", values)
        return {
            "rows": [{"key": {k: str(row[k]) for k in keys}, "title": str(row[table.title] or row[keys[0]]),
                      "hint": str(row[table.hint] if row[table.hint] is not None else "")}
                     for row in records[:PAGE_SIZE]],
            "next": offset + PAGE_SIZE if len(records) > PAGE_SIZE else None,
            "previous": max(0, offset - PAGE_SIZE) if offset else None,
        }

    def row(self, name: str, key: dict[str, str], start: int = 0):
        table = self._table(name)
        if set(key) != set(table.key.split()):
            raise QueryRejected("Supply the complete record key.")
        values = {"start": start + 1, "size": PART_SIZE + 1}
        where = " AND ".join(self._where(key, table.key.split(), values))
        fields = table.fields.split()
        with self._reader(name, fields) as (relation, query):
            if self.postgres:
                columns = ", ".join(f't."{field}"' for field in fields)
                record = f"SELECT row_to_json(r)::text AS body FROM (SELECT {columns} FROM {relation} t WHERE {where}) r"
                version = "encode(sha256(convert_to(body, 'UTF8')), 'hex')"
            else:
                columns = ", ".join(f"'{field}', t.{field}" for field in fields)
                record = f"SELECT json_object({columns}) AS body FROM {relation} t WHERE {where}"
                version = "record_version(body)"
            rows = query(f"SELECT substr(body,:start,:size) AS part, {version} AS version FROM ({record}) v LIMIT 1", values)
        if not rows:
            raise KeyError("Record not found")
        part = rows[0]["part"]
        return {"json": part[:PART_SIZE], "version": rows[0]["version"],
                "next": start + PART_SIZE if len(part) > PART_SIZE else None}
