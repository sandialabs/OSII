"""Bounded SELECT access to the open library. No optional database packages."""

from contextlib import closing, contextmanager
import json
import math
from pathlib import Path
import re
import sqlite3
from threading import BoundedSemaphore
import time

from .database_query import (
    BYTE_LIMIT, CELL_LIMIT, COLUMN_LIMIT, ROW_LIMIT, SQL_LIMIT, TIMEOUT_MS,
    QueryBusy, QueryRejected, QueryUnavailable,
)
from .inspection import snapshot
from .inspection_sources import SCHEMA
from .record_viewer import CATALOG, SCAN
from ..processing.scan_inventory import inventory_path


_ADMISSION = BoundedSemaphore(1)
_FUNCTIONS = frozenset("""
    abs avg coalesce count date datetime dense_rank glob group_concat ifnull instr
    json_array_length json_extract json_type json_valid julianday lag lead length
    like lower ltrim max min nullif rank replace round row_number rtrim strftime
    substr substring sum time total trim typeof unixepoch upper -> ->>
""".split())
_COMMENT = re.compile(r"\s+|--[^\n]*|/\*.*?\*/", re.S)


def _select_start(sql):
    start = 0
    while match := _COMMENT.match(sql, start):
        start = match.end()
    return re.match(r"(?:select|with)\b", sql[start:], re.I)


def _authorize(allowed):
    # SQLite calls this while compiling the complete statement, including subqueries.
    def check(action, first, second, database, source):
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            relation = allowed.get(first)
            # count(*) can report an empty column and no database name.
            if relation and (database == relation[0] or (database is None and not second)):
                if not second or second in relation[1]:
                    return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and (second or "").lower() in _FUNCTIONS:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    return check


def _cell(value):
    if isinstance(value, bytes):
        raise QueryRejected("Binary results are unavailable. Select text or numeric fields.")
    if isinstance(value, int) and abs(value) > 2**53 - 1:
        return str(value), False
    if isinstance(value, float) and not math.isfinite(value):
        return str(value), False
    if isinstance(value, str) and len(value) > CELL_LIMIT:
        return value[:CELL_LIMIT] + "… [cell truncated]", True
    return value, False


class SQLiteExplorer:
    def __init__(self, root: Path, scan: str | None = None):
        self.root = root.resolve()
        self.scan = scan

    def _uri(self, path: Path):
        if not path.is_file() or not path.resolve().is_relative_to(self.root):
            raise QueryUnavailable("The selected library database is unavailable.")
        return path.as_uri() + "?mode=ro"

    @contextmanager
    def _open(self, sql=""):
        path = inventory_path(self.root, self.scan) if self.scan else self.root / "state/catalog.sqlite3"
        try:
            with closing(sqlite3.connect(self._uri(path), uri=True, timeout=0.25, cached_statements=0)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA query_only=ON")
                history = self.root / "state/history.sqlite3"
                if not self.scan and history.is_file():
                    db.execute("ATTACH DATABASE ? AS history", (self._uri(history),))
                projection = None
                if not self.scan and any(name in sql.lower() for name in SCHEMA):
                    projection = snapshot(self.root)
                    db.execute("ATTACH DATABASE ? AS inspection", (projection.uri,))
                db.execute("BEGIN")
                physical = {(database, table) for database, table, kind, *_ in db.execute("PRAGMA table_list")
                            if kind == "table"}
                columns = {}
                allowed = {}
                for name, table in (SCAN if self.scan else CATALOG).items():
                    database = "history" if name == "product_history" else "main"
                    if (database, name) not in physical:
                        continue
                    fields = {column: dtype for _, column, dtype, *_ in
                              db.execute(f'PRAGMA {database}.table_info("{name}")')
                              if column in table.fields.split()}
                    if fields:
                        columns[name] = fields
                        allowed[name] = (database, fields)
                if not columns:
                    raise QueryUnavailable("This library has no queryable tables.")
                if not self.scan:
                    for name, declaration in SCHEMA.items():
                        fields = dict(column.split() for column in declaration.split(","))
                        columns[name] = fields
                        if projection:
                            allowed[name] = ("inspection", fields)
                db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
                db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, COLUMN_LIMIT)
                db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 100)
                db.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 20)
                db.setlimit(sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, 512)
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4_194_304)
                db.setlimit(sqlite3.SQLITE_LIMIT_VDBE_OP, 50_000)
                db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 0)
                db.set_authorizer(_authorize(allowed))
                deadline = time.monotonic() + TIMEOUT_MS / 1000
                db.set_progress_handler(lambda: time.monotonic() > deadline, 1000)
                yield db, columns, projection
        except sqlite3.Error:
            raise QueryUnavailable("Could not open the library for read-only queries. Retry after processing finishes.") from None

    def schema(self):
        with self._open() as (_, columns, _):
            return {
                "available": True, "backend": "sqlite",
                "tables": [{"name": name, "columns": [{"name": field, "type": dtype}
                            for field, dtype in fields.items()]} for name, fields in columns.items()],
                "limits": {"rows": ROW_LIMIT, "columns": COLUMN_LIMIT, "cell_characters": CELL_LIMIT,
                           "bytes": BYTE_LIMIT, "statement_timeout_ms": TIMEOUT_MS},
            }

    def query(self, sql: str, *, limit: int = 100):
        if not isinstance(sql, str) or len(sql) > SQL_LIMIT or "\0" in sql or not _select_start(sql):
            raise QueryRejected("Enter one SELECT or WITH query.")
        if type(limit) is not int or not 1 <= limit <= ROW_LIMIT:
            raise QueryRejected("Choose a row limit between 1 and 200.")
        if not _ADMISSION.acquire(blocking=False):
            raise QueryBusy("A database query is already running. Retry when it finishes.")
        started = time.monotonic()
        try:
            with self._open(sql) as (db, _, projection):
                try:
                    result = self._select(db, sql, limit, started)
                    if projection:
                        result.update(as_of=projection.as_of, warnings=projection.warnings)
                    return result
                except (MemoryError, OverflowError, UnicodeError):
                    raise QueryRejected("Query too large. Select fewer or shorter fields.") from None
                except sqlite3.Error as exc:
                    code = getattr(exc, "sqlite_errorcode", 0)
                    if code == sqlite3.SQLITE_INTERRUPT:
                        raise QueryUnavailable("Query timed out. Narrow the search or simplify the joins.") from None
                    if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                        raise QueryBusy("Library is busy. Retry shortly.") from None
                    if code == sqlite3.SQLITE_AUTH:
                        raise QueryRejected("Only approved library columns and read-only functions are available.") from None
                    if isinstance(exc, sqlite3.ProgrammingError):
                        raise QueryRejected("Run one query at a time, without parameters.") from None
                    # Expose identifiers for ordinary typing errors, never SQL, file paths or row values.
                    message = str(exc)
                    if re.fullmatch(r"(no such (column|table|function)|ambiguous column name): [\w.]{1,128}", message):
                        raise QueryRejected(message) from None
                    raise QueryRejected("SQLite could not run this query. Check the syntax, columns and query limits.") from None
        finally:
            _ADMISSION.release()

    @staticmethod
    def _select(db, sql, limit, started):
        cursor = db.execute(sql)
        if not cursor.description or len(cursor.description) > COLUMN_LIMIT:
            raise QueryRejected("Select between 1 and 32 result columns.")
        columns = [{"key": f"c{i}", "label": column[0][:200], "data_type": "json"}
                   for i, column in enumerate(cursor.description)]
        rows, used, truncated, limited = [], 0, 0, False
        for values in cursor:
            if len(rows) >= limit:
                limited = True
                break
            row = {}
            for column, value in zip(columns, values):
                cell, shortened = _cell(value)
                row[column["key"]] = cell
                truncated += int(shortened)
            used += len(json.dumps(row, ensure_ascii=False).encode())
            if used > BYTE_LIMIT:
                limited = True
                break
            rows.append(row)
        return {"columns": columns, "rows": rows, "row_count": len(rows), "limited": limited,
                "truncated_cells": truncated, "elapsed_ms": round((time.monotonic() - started) * 1000),
                "read_only": True}
