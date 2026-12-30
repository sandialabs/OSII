def test_collections_crud_api(client):
    create_resp = client.post(
        "/api/collections",
        json={"name": "favorites", "description": "favorite docs", "kind": "manual", "color": "#3333ff"},
    )
    assert create_resp.status_code == 200
    collection = create_resp.json()["collection"]
    collection_id = collection["id"]

    list_resp = client.get("/api/collections")
    assert list_resp.status_code == 200
    assert any(c["id"] == collection_id for c in list_resp.json()["collections"])

    get_resp = client.get(f"/api/collections/{collection_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["collection"]["name"] == "favorites"

    patch_resp = client.patch(
        f"/api/collections/{collection_id}",
        json={"name": "favorites-updated", "kind": "manual"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["collection"]["name"] == "favorites-updated"

    del_resp = client.delete(f"/api/collections/{collection_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["ok"] is True


def test_collection_members_api(client, sample_osii_object):
    file_id = sample_osii_object["file_id"]

    create_resp = client.post(
        "/api/collections",
        json={"name": "calibration", "description": "docs", "kind": "manual", "color": None},
    )
    collection_id = create_resp.json()["collection"]["id"]

    add_resp = client.post(
        f"/api/collections/{collection_id}/members",
        json={"file_ids": [file_id]},
    )
    assert add_resp.status_code == 200
    assert add_resp.json()["added"] == [file_id]

    list_resp = client.get(f"/api/collections/{collection_id}/members")
    assert list_resp.status_code == 200
    assert file_id in list_resp.json()["file_ids"]

    remove_resp = client.delete(f"/api/collections/{collection_id}/members/{file_id}")
    assert remove_resp.status_code == 200
    assert remove_resp.json()["removed"] is True


def test_collection_export_contains_only_selected_sidecar(client, sample_osii_object):
    import io
    import zipfile

    file_id = sample_osii_object["file_id"]
    collection_id = client.post("/api/collections", json={"name": "shareable"}).json()["collection"]["id"]
    client.post(f"/api/collections/{collection_id}/members", json={"file_ids": [file_id]})

    response = client.get(f"/api/collections/{collection_id}/export")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
    assert f"collections/{collection_id}/collection.toml" in names
    assert f"objects/{file_id}/meta.toml" in names
    assert not any(name.startswith("source/") for name in names)


def test_collection_default_color_is_stable_and_inspectable(client, temp_osii_root):
    import json
    import re
    import tomllib
    from osii.domain.catalog_db import rebuild_catalog

    for name, options in (("One", {}), ("Two", {"color": None}), ("Three", {"color": "  "})):
        created = client.post("/api/collections", json={"name": name, **options}).json()["collection"]
        color = created["color"]
        assert re.fullmatch("#[0-9A-F]{6}", color)
        identifier = created["id"]
        path = temp_osii_root / "collections" / identifier / "collection.toml"
        assert tomllib.loads(path.read_text())["collection"]["color"] == color
        url = "/api/collections/" + identifier
        assert client.patch(url, json={"name": name + " renamed"}).json()["collection"]["color"] == color
        rebuild_catalog(temp_osii_root)
        assert client.get(url).json()["collection"]["color"] == color
        row = client.post("/api/admin/database/records/row", json={"table": "collections", "key": {"id": identifier}})
        assert json.loads(row.json()["json"])["color"] == color
        assert client.patch(url, json={"color": "#123456"}).json()["collection"]["color"] == "#123456"
        assert client.patch(url, json={"color": ""}).json()["collection"]["color"] == "#123456"


def test_backfill_legacy_colors_is_repeatable_and_keeps_metadata(temp_osii_root):
    import sqlite3
    import tomllib
    from osii.domain.catalog_db import catalog_path, rebuild_catalog
    from osii.domain.scopes.collections import backfill_collection_colors, get_collection
    from osii.domain.storage.sidecar_authoring import SidecarCollectionStore

    directory = temp_osii_root / "collections" / "col-legacy"
    directory.mkdir(parents=True)
    path = directory / "collection.toml"
    path.write_text('[collection]\nid="col-legacy"\nname="Notes"\nupdated_utc="before"\n[custom]\nvalue=4\n')
    rebuild_catalog(temp_osii_root)
    expected = get_collection(temp_osii_root, "col-legacy")["color"]
    assert expected
    # Simulate a catalog written before automatic colors.
    with sqlite3.connect(catalog_path(temp_osii_root)) as db:
        db.execute("UPDATE collections SET color=NULL")
    db.close()
    backfill_collection_colors(temp_osii_root)
    saved = tomllib.loads(path.read_text())
    assert saved["custom"] == {"value": 4}
    assert saved["collection"]["updated_utc"] == "before"
    assert saved["collection"]["color"] == expected == get_collection(temp_osii_root, "col-legacy")["color"]
    modified = path.stat().st_mtime_ns
    backfill_collection_colors(temp_osii_root)
    assert path.stat().st_mtime_ns == modified
    store = SidecarCollectionStore(temp_osii_root)
    created = store.create("Another")
    assert created.metadata["color"] == get_collection(temp_osii_root, created.collection_id)["color"]
    assert get_collection(temp_osii_root, "col-legacy")["color"] == expected


def test_local_postgres_color_preferences():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from osii.api.postgres_routes import create_collection, update_collection
    from osii.domain.storage.authoring import collection_record
    from osii.domain.storage.postgres_library import PostgresLibrary

    settings = {}
    row = collection_record({"id": "col-1", "name": "Notes"}, [])
    library = PostgresLibrary.__new__(PostgresLibrary)
    library.backend = Mock()
    library.backend.collections.create.return_value = row
    library.backend.collections.get.return_value = row
    library.backend.collections.update.return_value = row
    library.setting = settings.get
    library.set_setting = settings.__setitem__
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(postgres_library=library)))
    default = library.collection_view(row)["color"]
    assert default and create_collection(request, {"name": "Notes"})["collection"]["color"] == default
    assert settings["collection_metadata:col-1"]["color"] == default
    for payload in [{"color": "#987654"}, {"name": "Renamed"}, {"color": None}]:
        assert update_collection(request, "col-1", payload)["collection"]["color"] == "#987654"
