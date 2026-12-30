"""Local SQL uses the same approved library columns as the record viewer."""

from contextlib import closing
import sqlite3
from uuid import uuid4

import pytest

from osii.domain.catalog_db import create_schema
from osii.domain.processing.scan_inventory import open_inventory
from osii.domain.storage import sqlite_query
from osii.domain.storage.database_query import QueryBusy, QueryRejected, QueryUnavailable
from osii.domain.storage.product_history import save_manifest
from osii.domain.storage.sqlite_query import SQLiteExplorer


@pytest.fixture
def library(tmp_path):
    path = tmp_path / "state/catalog.sqlite3"
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as db, db:
        create_schema(db)
        db.execute("ALTER TABLE documents ADD COLUMN secret TEXT DEFAULT 'excluded'")
        db.execute("CREATE TABLE accounts(password TEXT)")
        db.execute("CREATE VIEW leaked AS SELECT password FROM accounts")
        db.executemany("INSERT INTO documents(file_id,filename,source_relpath,status,updated_utc) VALUES(?,?,?,'done','today')",
                       [(str(i), f"issue {i}", "folder/" + str(i)) for i in range(3)])
        db.execute("INSERT INTO collections VALUES ('library','Set',NULL,'manual',NULL,'today','today')")
        db.execute("INSERT INTO collection_documents VALUES ('library', '1', 'today')")
    save_manifest(tmp_path, tmp_path / "objects/1/synth.txt", {"current": "v1", "body": "x" * 7000})
    return SQLiteExplorer(tmp_path)


def test_joins_ctes_history_and_bounds(library):
    tables = {t["name"]: t for t in library.schema()["tables"]}
    assert "product_history" in tables
    assert "secret" not in str(tables) and "accounts" not in tables
    response = library.query("""-- ordinary listing
        WITH items AS (SELECT file_id, filename FROM documents)
        SELECT filename, count(*) AS n FROM items JOIN collection_documents USING (file_id)
        GROUP BY filename ORDER BY n DESC;""")
    assert response["rows"] == [{"c0": "issue 1", "c1": 1}]
    assert library.query("SELECT count(*) FROM documents")["rows"] == [{"c0": 3}]
    assert library.query("SELECT COUNT(*) FROM product_history")["rows"] == [{"c0": 1}]
    preview = library.query("SELECT manifest, json_extract(manifest, '$.current') FROM product_history")
    assert preview["truncated_cells"] == 1 and preview["rows"][0]["c1"] == "v1"
    page = library.query("SELECT filename AS a, NULL AS a, 99999999999999999 FROM documents", limit=1)
    assert page["limited"] and page["read_only"] and page["row_count"] == 1
    assert page["rows"][0]["c1"] is None and page["rows"][0]["c2"] == "99999999999999999"


@pytest.mark.parametrize("sql", [
    "DELETE FROM documents", "PRAGMA query_only=0", "SELECT 1; SELECT 2", "ATTACH ':memory:' AS x",
    "WITH x AS (SELECT 1) UPDATE documents SET filename='changed' RETURNING filename",
    "WITH x AS (SELECT 1) DELETE FROM documents", "SELECT * FROM sqlite_master",
    "SELECT password FROM accounts", "SELECT count(*) FROM accounts", "SELECT * FROM leaked",
    "SELECT * FROM documents", "SELECT (SELECT secret FROM documents)", "SELECT rowid FROM documents",
    "SELECT * FROM pragma_table_info('accounts')", "SELECT load_extension('denied')",
    "SELECT randomblob(400000000)", "SELECT readfile('never')", "SELECT 1 INTO saved",
    "WITH RECURSIVE nums(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM nums) SELECT * FROM nums",
    "EXPLAIN SELECT 1", "SELECT 1\x00", "SELECT ?1", "SELECT " + ",".join(["1"] * 33),
])
def test_only_authorized_selects(library, sql):
    with pytest.raises(QueryRejected):
        library.query(sql)
    assert library.query("SELECT count(*) FROM documents WHERE filename='changed'")["rows"] == [{"c0": 0}]


def test_read_limits_and_missing_database(library, tmp_path, monkeypatch):
    with pytest.raises(QueryUnavailable):
        SQLiteExplorer(tmp_path / "missing").query("SELECT 1")
    assert not (tmp_path / "missing").exists()
    with sqlite_query._ADMISSION, pytest.raises(QueryBusy):
        library.query("SELECT 1")
    monkeypatch.setattr(sqlite_query, "TIMEOUT_MS", 0)
    with pytest.raises(QueryUnavailable, match="timed out"):
        library.query("SELECT count(*) FROM " + ", ".join(f"documents d{i}" for i in range(11)))
    assert library.query("SELECT 'still usable'")["row_count"] == 1


def test_does_not_follow_scans_outside_library(tmp_path):
    root = tmp_path / "library"
    path = root / "state/scans"
    path.mkdir(parents=True)
    run = uuid4().hex
    other = tmp_path / "outside.sqlite3"
    with closing(sqlite3.connect(other)) as db:
        db.execute("CREATE TABLE files(name TEXT)")
    try:
        (path / f"{run}.sqlite3").symlink_to(other)
    except OSError:
        pytest.skip("Symlinks unavailable")
    with pytest.raises(QueryUnavailable):
        SQLiteExplorer(root, run).query("SELECT name FROM files")


def test_scan_selection_isolated(client, temp_osii_root):
    run = uuid4().hex
    with closing(open_inventory(temp_osii_root, run)) as db, db:
        db.execute("INSERT INTO files(folder,name,bytes) VALUES (1,'example.pdf',7)")
    endpoint = "/api/admin/database"
    assert client.get(endpoint + "/schema?scan=../other").status_code == 422
    schema = client.get(endpoint + "/schema?scan=" + run).json()
    assert {t["name"] for t in schema["tables"]} == {"files", "folders"}
    data = client.post(endpoint + "/query?scan=" + run, json={"sql": "SELECT name, bytes FROM files"})
    assert data.json()["rows"] == [{"c0": "example.pdf", "c1": 7}]
    assert client.post(endpoint + "/query?scan=" + run, json={"sql": "SELECT * FROM documents"}).status_code == 422
