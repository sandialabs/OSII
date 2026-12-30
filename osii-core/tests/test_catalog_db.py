import json
import os
import sqlite3
from unittest.mock import patch

import pytest

import osii.domain.catalog_db as catalog_db
from osii.domain.catalog_db import catalog_path, list_documents, rebuild_catalog, verify_catalog
from osii.domain.scopes.collections import init_collections_db, list_collections
from osii.domain.storage.folders import write_folder_manifest
from osii.domain.storage.objects import write_meta_toml, write_provenance_toml


def test_catalog_rebuild_closes_temporary_descriptor(temp_osii_root):
    with patch("osii.domain.catalog_db.os.close", wraps=os.close) as close:
        rebuild_catalog(temp_osii_root)

    close.assert_called_once()


def test_catalog_rebuild_closes_sqlite_before_atomic_replace(temp_osii_root):
    real_connect = catalog_db._connect_path
    real_replace = os.replace
    tracked_connections = []

    class TrackedConnection:
        def __init__(self, connection):
            self.connection = connection
            self.closed = False

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def close(self):
            self.connection.close()
            self.closed = True

    def tracked_connect(path):
        connection = TrackedConnection(real_connect(path))
        tracked_connections.append(connection)
        return connection

    def assert_closed_then_replace(source, target):
        assert tracked_connections[-1].closed is True
        real_replace(source, target)

    with (
        patch("osii.domain.catalog_db._connect_path", side_effect=tracked_connect),
        patch("osii.domain.catalog_db.os.replace", side_effect=assert_closed_then_replace),
    ):
        rebuild_catalog(temp_osii_root)

    assert tracked_connections


def test_catalog_connection_closes_if_database_setup_fails(tmp_path):
    class FailingConnection:
        closed = False
        row_factory = None

        def execute(self, _statement):
            raise sqlite3.DatabaseError("file is not a database")

        def close(self):
            self.closed = True

    connection = FailingConnection()
    with patch("osii.domain.catalog_db.sqlite3.connect", return_value=connection):
        with pytest.raises(sqlite3.DatabaseError, match="file is not a database"):
            catalog_db._connect_path(tmp_path / "catalog.sqlite3")

    assert connection.closed is True


def test_catalog_rebuild_and_cursor_pagination(temp_osii_root):
    write_folder_manifest(temp_osii_root, "root", "", [{"source_relpath": f"docs/{index:03}.txt", "file_id": f"file-{index:03}"} for index in range(12)], [], None, None)
    result = rebuild_catalog(temp_osii_root)
    assert result["counts"]["documents"] == 12
    first = list_documents(temp_osii_root, limit=5, suffix="txt")
    second = list_documents(temp_osii_root, limit=5, cursor=first["next_cursor"])
    assert first["total"] == 12
    assert {item["file_id"] for item in first["items"]}.isdisjoint(item["file_id"] for item in second["items"])
    assert verify_catalog(temp_osii_root)["ok"] is True


def test_browse_pages_recorded_locations_and_ignores_unprocessed_manifest_entries(client, temp_osii_root):
    paths = {
        "one": "source/Team_%/report.txt",
        "two": "source/Team_%/nested/report.txt",
        "three": "external/Volumes/other/report.txt",
        "four": "source/team_%/separate.txt",
    }
    for identifier, path in paths.items():
        write_meta_toml(temp_osii_root, identifier, path, path.split("/")[-1], "text/plain", 12, "2026-01-01T00:00:00Z", identifier)
        write_provenance_toml(temp_osii_root, identifier, "test", status="done", extractor_name="native_text", extractor_version="1")
    write_folder_manifest(temp_osii_root, "legacy", "Team_%", [
        {"source_relpath": "source/Team_%/failed.pdf", "file_id": "failed"},
    ], [], None, None)
    rebuild_catalog(temp_osii_root)

    def browse(**params):
        response = client.get("/api/catalog/browse", params=params)
        assert response.status_code == 200, response.text
        return response.json()

    assert [row["path"] for row in browse()["items"]] == ["external", "source"]
    assert [row["name"] for row in browse(query="Other locations")["items"]] == ["Other locations"]
    first = browse(path="source/Team_%", limit=1)
    assert first["has_more"] and first["items"][0]["path"] == "source/Team_%/nested"
    second = browse(path="source/Team_%", limit=1, offset=1)
    assert not second["has_more"] and second["items"][0]["file_id"] == "one"
    assert not browse(path="source/Team_%", query="failed")["items"]
    assert browse(path="external/Volumes/other")["items"][0]["file_id"] == "three"


def test_duplicate_legacy_folder_paths_rebuild_without_deleting_manifests(temp_osii_root):
    first = write_folder_manifest(temp_osii_root, "old-root", "", [], [], None, None)
    newest = write_folder_manifest(temp_osii_root, "new-root", "", [], [], None, None)
    result = rebuild_catalog(temp_osii_root)
    assert result["counts"]["folders"] == 1
    assert catalog_db.list_folders(temp_osii_root)[0]["folder_id"] == "new-root"
    assert first.exists() and newest.exists()
    assert verify_catalog(temp_osii_root)["ok"] is True


def test_corrupt_catalog_is_quarantined_and_rebuilt(temp_osii_root):
    path = catalog_path(temp_osii_root)
    path.write_bytes(b"not sqlite")
    page = list_documents(temp_osii_root)
    assert page["items"] == []
    assert list(path.parent.glob("catalog.corrupt-*.sqlite3"))


def test_legacy_collection_database_migrates_to_canonical_files(temp_osii_root):
    legacy = temp_osii_root / ".collections" / "collections.sqlite"
    legacy.parent.mkdir(parents=True)
    with sqlite3.connect(legacy) as conn:
        conn.executescript("CREATE TABLE collections(id TEXT PRIMARY KEY,name TEXT,description TEXT,kind TEXT,color TEXT,created_utc TEXT,updated_utc TEXT); CREATE TABLE collection_documents(collection_id TEXT,file_id TEXT,created_utc TEXT);")
        conn.execute("INSERT INTO collections VALUES (?,?,?,?,?,?,?)", ("col-old", "Old", "legacy", "manual", None, "2026-01-01Z", "2026-01-01Z"))
        conn.execute("INSERT INTO collection_documents VALUES (?,?,?)", ("col-old", "file-a", "2026-01-01Z"))
    init_collections_db(temp_osii_root)
    assert (temp_osii_root / "collections" / "col-old" / "collection.toml").exists()
    assert json.loads((temp_osii_root / "collections" / "col-old" / "members.jsonl").read_text())["file_id"] == "file-a"
    assert list_collections(temp_osii_root)[0]["document_count"] == 1


def test_content_revisions_can_share_a_source_path_after_cache_upgrade(temp_osii_root):
    manifest = write_folder_manifest(temp_osii_root, "root", "", [
        {"source_relpath": "report.pdf", "file_id": "old-content"},
    ], [], None, None)
    rebuild_catalog(temp_osii_root)
    with sqlite3.connect(catalog_path(temp_osii_root)) as conn:
        conn.execute("UPDATE catalog_meta SET value='3' WHERE key='schema_version'")
    write_folder_manifest(temp_osii_root, "root", "", [
        {"source_relpath": "report.pdf", "file_id": "old-content"},
        {"source_relpath": "report.pdf", "file_id": "new-content"},
    ], [], None, None)
    assert catalog_db.upsert_document(temp_osii_root, "new-content")
    page = list_documents(temp_osii_root, limit=1)
    second = list_documents(temp_osii_root, limit=1, cursor=page["next_cursor"])
    assert page["total"] == 2
    assert {page["items"][0]["file_id"], second["items"][0]["file_id"]} == {"old-content", "new-content"}
    assert manifest.exists()
    assert rebuild_catalog(temp_osii_root)["counts"]["documents"] == 2


def test_browse_libraries_project_saved_paths_without_changing_collection_membership(client, temp_data_root, temp_osii_root):
    from osii.domain.processing.pathing import external_catalog_path
    from osii.domain.scopes.membership import list_scope_file_ids

    home = temp_data_root.parent.parent
    archive = home / "archive_%"
    paths = {
        "on-disk": f"{temp_data_root.name}/report.txt",
        "offline": external_catalog_path(archive / "report.txt"),
        "nested": external_catalog_path(archive / "reports" / "report.txt"),
        "neighbor": external_catalog_path(archive.with_name(archive.name + "-elsewhere") / "report.txt"),
    }
    for identifier, path in paths.items():
        write_meta_toml(temp_osii_root, identifier, path, "report.txt", "text/plain", 12,
                        "2026-01-01T00:00:00Z", identifier)
        write_provenance_toml(temp_osii_root, identifier, "test", status="done",
                              extractor_name="native_text", extractor_version="1")
    rebuild_catalog(temp_osii_root)
    route = "/api/catalog/libraries"
    assert client.get(route).json()["items"][0]["path"] == str(temp_data_root)
    assert not archive.exists()
    saved = client.post(route, json={"path": str(archive)})
    assert saved.status_code == 200, saved.text
    library = saved.json()
    assert client.post(route, json={"path": str(archive / ".")}).json()["id"] == library["id"]

    response = client.get("/api/catalog/browse", params={"library": library["id"]})
    assert [(row["name"], row["file_id"]) for row in response.json()["items"]] == [
        ("reports", None), ("report.txt", "offline"),
    ]
    response = client.get("/api/catalog/browse", params={"library": library["id"], "path": "reports"})
    assert response.json()["items"][0]["file_id"] == "nested"
    assert client.get("/api/catalog/browse", params={"library": library["id"], "path": "../my_data"}).status_code == 422

    # A root above the intake location can contain both stored path namespaces.
    ancestor = client.post(route, json={"path": str(home)}).json()
    response = client.get("/api/catalog/browse", params={"library": ancestor["id"]})
    assert {row["path"] for row in response.json()["items"]} == {
        archive.name, archive.name + "-elsewhere", temp_data_root.parent.name,
    }
    subfolder = f"{temp_data_root.parent.name}/{temp_data_root.name}"
    response = client.get("/api/catalog/browse", params={"library": ancestor["id"], "path": subfolder})
    assert response.json()["items"][0]["file_id"] == "on-disk"

    collection = client.post("/api/collections", json={"name": "Cross-library review"}).json()["collection"]
    members = ["offline", "on-disk"]
    assert client.post(f"/api/collections/{collection['id']}/members", json={"file_ids": members}).is_success
    assert client.patch(f"{route}/{library['id']}", json={"name": "Archived reports"}).is_success
    assert any(item["name"] == "Archived reports" for item in client.get(route).json()["items"])
    assert client.delete(f"{route}/{library['id']}").is_success
    assert set(list_scope_file_ids(temp_osii_root, {"scope_type": "collection", "collection_id": collection["id"]})) == set(members)
    assert not archive.exists()


def test_mounted_browse_library_rejects_other_locations(client, test_app, tmp_path, monkeypatch):
    monkeypatch.setitem(test_app.state._state, "filesystem_mode", "mounted")
    response = client.post("/api/catalog/libraries", json={"path": str(tmp_path / "elsewhere")})
    assert response.status_code == 403
    assert client.post("/api/catalog/libraries", json={"path": "relative/path"}).status_code == 422
