from pathlib import Path

from osii.domain.catalog_db import ensure_catalog, rebuild_catalog
from osii.domain.file_visibility import excluded_source
from osii.domain.scopes.collections import add_documents_to_collection, create_collection
from osii.domain.scopes.membership import list_scope_file_ids


def test_policy_distinguishes_originals_from_packages():
    for path in (r"C:\share\archive.OsIi\objects\text.txt", ".osii/meta.toml", "doc.osii.zip",
                 "osii-package.json", "one-OSII-sidecar.zip", "one-osii-sidecar (1).zip", "THUMBS.db", "._draft", "~$slides.ppt"):
        assert excluded_source(path)
    for path in ("osii research.pdf", "OSII.docx", "meta.toml", "osii-data/uploads/paper.txt", "archive.zip"):
        assert not excluded_source(path)


def test_storage_cannot_be_selected_even_with_hidden_files(client, temp_data_root, temp_upload_root):
    other = temp_data_root / "other.osii"
    other.mkdir()
    internal = other / "text.txt"
    internal.write_text("derived")
    source = temp_data_root / "OSII notes.txt"
    source.write_text("original")
    (temp_data_root / "Thumbs.db").touch()
    try:
        (temp_data_root / "link.txt").symlink_to(internal)
    except OSError:
        pass
    body = {"queue_paths": [str(temp_data_root)], "show_hidden": True,
            "include_patterns": "*", "include_subfolders": True}
    preview = client.post("/api/resolve", json=body)
    assert preview.is_success, preview.text
    assert [row["path"] for row in preview.json()["resolved_files"]] == [str(source)]
    page = client.get("/api/browse/page", params={"path": str(temp_data_root), "show_hidden": True})
    assert [row["name"] for row in page.json()["entries"] if row["type"] != "link"] == [source.name]
    for route in ("/api/resolve", "/api/runs"):
        denied = client.post(route, json={**body, "queue_paths": [str(internal)]})
        assert denied.status_code == 422 and "original document" in denied.text
    uploaded = client.post("/api/uploads", files=[("files", ("notes.txt", b"doc")),
                                                 ("files", ("index.osii.zip", b"sidecar"))])
    assert uploaded.status_code == 422
    assert not any(p.is_file() for p in temp_upload_root.rglob("*"))


def test_preexisting_sidecar_is_hidden_without_destroying_history(tmp_path: Path):
    root = tmp_path / ".osii"
    for key, source in (("real", "source/paper.txt"), ("derived", "source/.osii/objects/id/text.txt")):
        folder = root / "objects" / key
        folder.mkdir(parents=True)
        (folder / "meta.toml").write_text(f'[file]\nsource_relpath="{source}"')
        (folder / "provenance.toml").write_text('[provenance]\nstatus="done"')
    rebuild_catalog(root)
    collection = create_collection(root, name="Archive")
    add_documents_to_collection(root, collection["id"], ["real", "derived"])
    assert ensure_catalog(root)["ok"]
    for canonical in (True, False):
        for scope in ({"scope_type": "root"}, {"scope_type": "collection","collection_id": collection["id"]}):
            assert list_scope_file_ids(root, scope, canonical=canonical) == ["real"]
    assert (root / "objects" / "derived" / "meta.toml").exists()
