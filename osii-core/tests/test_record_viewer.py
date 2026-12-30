"""Record inspection reads existing rows without repairing, scanning or writing them."""

import json
import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from osii.api.record_routes import create_record_router
from osii.domain.catalog_db import create_schema
from osii.domain.processing.scan_inventory import open_inventory
from osii.domain.storage.product_history import save_manifest

API = "/api/admin/database/records"


@pytest.fixture
def records(tmp_path):
    path = tmp_path / "state/catalog.sqlite3"
    path.parent.mkdir()
    app = FastAPI()
    app.state.osii_root = tmp_path
    app.include_router(create_record_router(authorize=lambda: None))
    with closing(sqlite3.connect(path)) as db, db:
        create_schema(db)
        db.execute("ALTER TABLE documents ADD COLUMN private_token TEXT DEFAULT 'never-show'")
        db.execute("CREATE TABLE accounts(password TEXT)")
        db.executemany("INSERT INTO documents(file_id,filename,source_relpath,status,updated_utc) VALUES(?,?,?,'done','today')",
                       [(f"file{i:02}", f"file{i}.pdf", f"reports/file{i}.pdf") for i in range(31)])
        db.execute("INSERT INTO folders VALUES ('abc','reports',NULL,NULL)")
        db.execute("INSERT INTO collections VALUES ('set', 'Review', NULL, 'manual', NULL,'then','now')")
        db.execute("INSERT INTO collection_documents VALUES ('set', 'file01', 'today')")
        db.execute("INSERT INTO artifacts VALUES ('folder','abc','table','reports/data.json',NULL)")
    return TestClient(app), path


def test_inspect_records_and_follow_keys(records):
    client, path = records
    original = path.read_bytes()
    assert client.get(API).json()["backend"] == "sidecar"
    first = client.post(API + "/list", json={"table": "documents"}).json()
    assert len(first["rows"]) == first["next"] == 30
    last = client.post(API + "/list", json={"table": "documents", "offset": first["next"]}).json()
    assert len(last["rows"]) == 1 and last["next"] is None and last["previous"] == 0
    assert client.post(API + "/list", json={"table": "documents", "search": "%' OR 1=1 --"}).json()["rows"] == []
    for table, filters in [
        ("documents", {"file_id": "file01"}), ("catalog_meta", {"key": "schema_version"}),
        ("collection_documents", {"file_id": "file01"}), ("collections", {"id": "set"}),
        ("folders", {"folder_id": "abc"}), ("artifacts", {"scope_type": "folder", "scope_id": "abc"}),
    ]:
        response = client.post(API + "/list", json={"table": table, "filters": filters})
        [entry] = response.json()["rows"]
        response = client.post(API + "/row", json={"table": table, "key": entry["key"]})
        assert response.headers["cache-control"] == "no-store"
        row = json.loads(response.json()["json"])
        assert filters.items() <= row.items()
        if table == "documents":
            assert row["mime"] is None and row["filename"] == "file1.pdf"
            assert len(row) == 12 and "private_token" not in row
    assert path.read_bytes() == original
    assert not (path.parent / "history.sqlite3").exists()


def test_history_is_complete_and_change_detectable(records, tmp_path):
    client, _ = records
    relative = "objects/file01/synth.txt"
    payload = {"current": "a", "example": "🗂\n" * 40000}
    save_manifest(tmp_path, tmp_path / relative, payload)
    for scope, count in [("file01", 1), ("file0", 0), ("%", 0)]:
        filters = {"scope_type": "object", "scope_id": scope}
        page = client.post(API + "/list", json={"table": "product_history", "filters": filters})
        assert len(page.json()["rows"]) == count
    body = {"table": "product_history", "key": {"path": relative}}
    parts = []
    while True:
        result = client.post(API + "/row", json=body).json()
        parts.append(result)
        if result["next"] is None:
            break
        body["start"] = result["next"]
    assert len(parts) > 1 and len({part["version"] for part in parts}) == 1
    row = json.loads("".join(part["json"] for part in parts))
    assert json.loads(row["manifest"]) == payload
    save_manifest(tmp_path, tmp_path / relative, {"current": "b"})
    assert client.post(API + "/row", json=body).json()["version"] != parts[0]["version"]


def test_scans_are_separate_and_explicit(records, tmp_path):
    client, _ = records
    scan = uuid4().hex
    with closing(open_inventory(tmp_path, scan)) as db, db:
        db.execute("INSERT INTO files(folder,name,bytes) VALUES (1,'scan.txt',1)")
    assert client.get(API, params={"scan": scan}).json()["backend"] == "scan"
    data = client.post(API + "/list", json={"scan": scan, "table": "files", "filters": {"folder": "1"}}).json()
    assert data["rows"][0]["title"] == "scan.txt"
    assert client.get(API, params={"scan": "../catalog"}).status_code == 422
    assert client.post(API + "/list", json={"table": "files"}).status_code == 422


def test_only_declared_rows_and_tables(records):
    client, path = records
    for table in ["accounts", "settings", "jobs", "sqlite_schema", "documents; DELETE FROM documents"]:
        assert client.post(API + "/list", json={"table": table}).status_code == 422
    for extra in [{"filters": {"private_token": "x"}}, {"sql": "SELECT * FROM accounts"}, {"offset": -1}]:
        assert client.post(API + "/list", json={"table": "documents", **extra}).status_code == 422
    for key, status in [({"file_id": "gone"}, 404), ({"rowid": "2"}, 422)]:
        assert client.post(API + "/row", json={"table": "documents", "key": key}).status_code == status
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TABLE folders")
        db.execute("CREATE VIEW folders AS SELECT password FROM accounts")
    assert client.post(API + "/list", json={"table": "folders"}).status_code == 503

    def deny():
        raise HTTPException(403)

    app = FastAPI()
    app.include_router(create_record_router(authorize=deny))
    assert TestClient(app).get(API).status_code == 403
