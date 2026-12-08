"""Local revision history must never require a nested filesystem write."""

import errno
import hashlib
from io import BytesIO
import json
import sqlite3
import zipfile

from osii.domain.artifacts import products
from osii.domain.artifacts.read_enrichments import list_scope_enrichments
from osii.domain.osii_packages import create_collection_package, import_package
from osii.domain.scopes.collections import add_documents_to_collection, create_collection
from osii.domain.storage.atomic import atomic_write_text
from osii.domain.storage.product_history import database_path, load_manifest
from osii.domain.storage.filesystem import filesystem_path
from osii.domain.storage.store import ensure_osii_store_layout


FILE_ID = "sha256-" + "a" * 64


def test_long_product_path_reads_from_database_when_its_projection_cannot_be_written(tmp_path, monkeypatch):
    root = tmp_path / ".osii"
    directory = root / "objects" / FILE_ID / "enrichments"
    # On short test roots, add enough nesting to exceed Win32 MAX_PATH with
    # the old history path. The database address stays near the library root.
    bundle = "bundle-" + "x" * 125
    path = directory / bundle / "summary.json"
    assert len(str(products._directory(path) / "manifest.json")) > 260

    def reject_long_projection(*args):
        raise OSError(errno.ENAMETOOLONG, "simulated Windows compatibility view limit")

    monkeypatch.setattr(products, "atomic_write_text", reject_long_projection)
    first = products.publish_product(root, path, {"title": "Generated"})
    second = products.publish_product(root, path, {"title": "Edited"}, origin="human")
    assert not filesystem_path(path.parent / ".history").exists()
    assert not filesystem_path(path).exists()
    assert products.read_product(root, path) == {
        "current": second["id"], "data": {"title": "Edited"}, "revisions": [first, second],
    }
    assert products.list_product_paths(root, directory, recursive=True) == [path]
    archived = list_scope_enrichments(root, {"scope_type": "object", "file_id": FILE_ID})
    assert archived[0]["files"][0]["name"] == path.name
    with sqlite3.connect(database_path(root)) as conn:
        assert conn.execute("SELECT path FROM product_history").fetchone()[0] == (
            f"objects/{FILE_ID}/enrichments/{bundle}/summary.json"
        )


def test_existing_history_is_read_only_until_first_write_and_its_ids_survive(tmp_path):
    root = tmp_path / ".osii"
    path = root / "objects" / FILE_ID / "synth.txt"
    legacy = path.parent / ".history" / hashlib.sha256(path.name.encode()).hexdigest() / "manifest.json"
    original = {
        "id": "original", "origin": "generated", "data": {"artifact_type": "text", "text": "Earlier summary"},
        "provenance": {"source": "fixture"},
    }
    prior = {"filename": path.name, "current": original["id"], "revisions": [original]}
    encoded = json.dumps(prior)
    atomic_write_text(legacy, encoded)
    atomic_write_text(path, original["data"]["text"])
    assert products.read_product(root, path)["revisions"] == [original]
    assert not database_path(root).exists()

    new = products.publish_product(root, path, {"artifact_type": "text", "text": "Newer summary"}, origin="human")
    assert new["parent"] == original["id"]
    assert filesystem_path(legacy).read_text(encoding="utf-8") == encoded
    assert load_manifest(root, path)["revisions"] == [original, new]
    products.delete_product(root, path)
    assert products.read_product(root, path)["data"] is None
    assert products.list_product_paths(root, path.parent) == []


def test_portable_collection_round_trip_preserves_sqlite_revisions_without_extracting_history_files(tmp_path):
    source = tmp_path / "in" / ".osii"
    target = tmp_path / "out" / ".osii"
    ensure_osii_store_layout(source)
    ensure_osii_store_layout(target)
    meta = source / "objects" / FILE_ID / "meta.toml"
    atomic_write_text(meta, '[file]\nfilename="report.txt"\nsource_relpath="report.txt"\n')
    collection = create_collection(source, name="Reports")
    add_documents_to_collection(source, collection["id"], [FILE_ID])
    relative = meta.parent.relative_to(source) / "enrichments" / "profile.json"
    products.publish_product(source, source / relative, {"title": "Original"})
    products.publish_product(source, source / relative, {"title": "Edited"}, origin="human")
    scope_relative = "enrichments/report.json"
    scope_path = source / "collections" / collection["id"] / scope_relative
    products.publish_product(source, scope_path, {"title": "Collection report"})
    archive = create_collection_package(source, collection["id"])
    with zipfile.ZipFile(BytesIO(archive)) as package:
        assert any(name.endswith("/manifest.json") and "/.history/" in name for name in package.namelist())
        assert not any(name.endswith(".sqlite3") for name in package.namelist())

    result = import_package(target, archive)
    assert products.read_product(target, target / relative) == products.read_product(source, source / relative)
    target_scope = target / "collections" / result["collection_id"] / scope_relative
    assert products.read_product(target, target_scope) == products.read_product(source, scope_path)
    assert not list(target.rglob(".history"))
    assert database_path(target).is_file()
