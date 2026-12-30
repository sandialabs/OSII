from pathlib import Path

from fastapi.testclient import TestClient

from osii.domain.processing.jobs import configure_job_store
from osii.domain.storage.local_libraries import active_root


def test_desktop_keeps_the_locked_profile_and_preserves_source_registry(
    client, temp_data_root, temp_osii_root, monkeypatch,
):
    from osii.domain.storage.local_libraries import registry_path

    registry = registry_path(temp_osii_root)
    registry.parent.mkdir(exist_ok=True)
    saved = '{"active":"second","items":{"default":{"name":"First"},"second":{"name":"Second"}}}'
    registry.write_text(saved)
    monkeypatch.setenv("OSII_STANDALONE", "1")
    monkeypatch.setenv("OSII_DESKTOP_LIBRARY_NAME", "My archive")
    assert active_root(temp_osii_root) == temp_osii_root
    response = client.get("/api/libraries").json()
    assert response["active"] == "default"
    assert [row["name"] for row in response["items"]] == ["My archive"]
    assert client.post("/api/libraries/second/open").status_code == 409
    assert client.patch("/api/libraries/default", json={"name": "Changed"}).status_code == 409
    assert client.post("/api/libraries", json={"name": "New", "path": str(temp_data_root)}).status_code == 409
    assert registry.read_text() == saved


def test_library_style_follows_the_library_and_survives_rename(client, temp_osii_root, tmp_path):
    from osii.domain.storage.local_libraries import read_registry
    configure_job_store(temp_osii_root)
    original = client.get("/api/libraries").json()["items"][0]
    assert original["emoji"] == "📚" and original["color"] == "#007481"
    folder = tmp_path / "Research"
    folder.mkdir()
    style = {"emoji": "🔭", "color": "#6046AC"}
    created = client.post("/api/libraries", json={"name": "Sky", "path": str(folder), **style})
    identifier = created.json()["id"]
    assert client.post(f"/api/libraries/{identifier}/open").is_success
    assert client.patch(f"/api/libraries/{identifier}", json={"name": "Stars"}).is_success
    assert client.patch("/api/libraries/default", json={"name": "Home", "emoji": "🗂️", "color": "#993300"}).is_success
    for invalid in ({"emoji": "ABC"}, {"emoji": "📚📚"}, {"color": "url(x)"}, {"color": "#abc"}):
        assert client.patch(f"/api/libraries/{identifier}", json={"name": "Wrong", **invalid}).status_code == 422
    items = client.get("/api/libraries").json()["items"]
    assert items[0]["emoji"] == "🗂️" and items[0]["color"] == "#993300"
    assert items[1] == {"id": identifier, "name": "Stars", "path": str(folder), "files": 0, **style}
    assert read_registry(temp_osii_root)["items"][identifier]["emoji"] == "🔭"


def test_intake_stays_under_each_library_root(client, temp_data_root, temp_osii_root, tmp_path):
    configure_job_store(temp_osii_root)
    sibling = temp_data_root.with_name(temp_data_root.name + "-other")
    sibling.mkdir()
    second = client.post("/api/libraries", json={"name": "Other", "path": str(sibling)}).json()["id"]
    for root in (temp_data_root, sibling):
        (root / "article.txt").write_text(root.name)
    for identifier, source, outside in (("default", temp_data_root, sibling), (second, sibling, temp_data_root)):
        assert client.post(f"/api/libraries/{identifier}/open").is_success
        paths = [str(source / "article.txt"), str(outside / "article.txt")]
        for endpoint in ("/api/resolve", "/api/runs"):
            for body in ({"source_tree": str(outside), "queue_paths": paths[1:]},
                         {"queue_paths": paths}, {"queue_paths": [str(outside)]}):
                response = client.post(endpoint, json=body)
                assert response.status_code == 422
                assert "library folder" in response.json()["detail"]
        assert client.get("/api/queue/activity").json()["queued"] == 0
        preview = client.post("/api/resolve", json={"source_tree": str(source), "metadata_only": True})
        assert [item["path"] for item in preview.json()["resolved_files"]] == paths[:1]


def test_browse_cursor_expires_when_switching_libraries(client, temp_data_root, temp_osii_root):
    configure_job_store(temp_osii_root)
    other = temp_data_root.with_name("other-library")
    other.mkdir()
    library = client.post("/api/libraries", json={"name": "Other", "path": str(other)}).json()
    for name in ("first.txt", "second.txt"):
        (temp_data_root / name).write_text(name)
    page = client.get("/api/browse/page", params={"path": str(temp_data_root), "limit": 1})
    cursor = page.json()["cursor"]
    assert cursor
    assert client.post(f"/api/libraries/{library['id']}/open").is_success
    assert client.get("/api/browse/page", params={"cursor": cursor}).status_code == 410
    assert client.get("/api/browse/page", params={"path": str(other)}).is_success


def test_local_intake_rechecks_resolved_paths_when_queueing(client, temp_data_root, tmp_path):
    import pytest

    picked = temp_data_root / "notes.txt"
    picked.write_text("Reviewed file")
    payload = {"queue_paths": [str(picked)], "metadata_only": True}
    assert client.post("/api/resolve", json=payload).is_success
    outside = tmp_path / "unrelated.txt"
    outside.write_text("Outside the library")
    picked.unlink()
    try:
        picked.symlink_to(outside)
    except OSError:
        pytest.skip("Creating symlinks requires permission on this platform")
    assert client.post("/api/runs", json=payload).status_code == 422
    walk = client.post("/api/resolve", json={"queue_paths": [str(temp_data_root)]})
    assert walk.json()["resolved_files"] == []


def test_libraries_keep_catalog_jobs_and_originals_separate(test_app, temp_data_root, temp_osii_root, tmp_path):
    configure_job_store(temp_osii_root)
    source = tmp_path / "Archive"
    source.mkdir()
    (source / "article.txt").write_text("New library")
    old = temp_osii_root / "test.txt"
    old.write_text("Existing library")
    with TestClient(test_app) as client:
        item = {"name": "Local archive", "path": str(source)}
        response = client.post("/api/libraries", json=item)
        assert response.status_code == 200, response.text
        identifier = response.json()["id"]
        assert client.post("/api/libraries", json={**item, "name": "Duplicate"}).status_code == 422
        assert client.post("/api/libraries", json={"path": str(temp_osii_root), "name": "Data"}).status_code == 422
        assert client.post("/api/libraries/missing/open").status_code == 404
        assert client.get("/artifact/test.txt").text == "Existing library"
        assert client.post(f"/api/libraries/{identifier}/open").status_code == 200
        root = active_root(temp_osii_root)
        assert root != temp_osii_root
        assert client.get("/artifact/test.txt").status_code == 404
        assert str(source) in client.get("/api/browse/roots").json()["items"]
        assert client.get("/api/catalog/libraries").json()["items"][0]["path"] == str(source)
        assert client.get("/api/volume/health").status_code == 200
        assert client.get("/api/runs", headers={"X-OSII-Library": "default"}).status_code == 409
        (root / "test.txt").write_text("Second library")
        assert client.get("/artifact/test.txt").text == "Second library"
        queued = client.post("/api/runs", json={"queue_paths": [str(source / "article.txt")]})
        assert queued.status_code == 200, queued.text
        run = queued.json()["id"]
        assert client.post("/api/libraries/default/open").status_code == 409
        assert client.post(f"/api/runs/{run}/pause").status_code == 200
        source.rename(tmp_path / "disconnected")
        assert client.post("/api/libraries/default/open").status_code == 200
        assert client.get(f"/api/runs/{run}").status_code == 404
        assert client.get("/api/queue/activity").json()["paused"] == 0
        assert client.get("/artifact/test.txt").text == "Existing library"
        assert client.patch(f"/api/libraries/{identifier}", json={"name": "Renamed"}).status_code == 200
        assert client.post(f"/api/libraries/{identifier}/open").status_code == 200
    with TestClient(test_app) as reopened:
        assert reopened.get("/api/libraries").json()["active"] == identifier
        assert reopened.get("/api/libraries").json()["items"][1]["name"] == "Renamed"
        assert reopened.get("/api/queue/activity").json()["paused"] == 1
        assert reopened.get("/artifact/test.txt").text == "Second library"
