"""Seed a separate sample library without opening personal files or calling a model."""

import json
from pathlib import Path
import sys

from osii.domain.storage.atomic import atomic_write_text
from osii.library_lock import LibraryLock


EXAMPLE_ID = "03f8cb24-b153-4cae-9e78-9dd2e2bf23ce"
FILENAME = "nist-cloud-computing.pdf"
SCAN_NAME = "Example scan — cloud computing.png"


def example_profile(directory: Path) -> dict | None:
    location = directory.resolve() / "example"
    source, root, config = (location / name for name in ("Documents", ".osii", "config"))
    marker = root / "state" / "example.json"
    if marker.is_file() and (source / FILENAME).is_file() and (source / SCAN_NAME).is_file():
        return {"id": EXAMPLE_ID, "name": "Example library", "version": 1,
                "source": str(source), "library": str(root), "config": str(config), "example": True,
                "example_files": json.loads(marker.read_text(encoding="utf-8"))}


def prepare_example(directory: Path) -> None:
    if example_profile(directory):
        return
    location = directory.resolve() / "example"
    source, root, config = (location / name for name in ("Documents", ".osii", "config"))
    for path in (source, root, config):
        path.mkdir(parents=True, exist_ok=True)
    with LibraryLock(root):
        files = _seed(source, root)
        atomic_write_text(root / "state" / "example.json", json.dumps(files))


def _seed(source: Path, root: Path) -> dict:
    import pymupdf
    from osii.domain.scopes.collections import add_documents_to_collection, create_collection, list_collections
    from osii.extraction.common import init_doc_context, initialize_bundle
    from osii.extraction.native_text_extractor import NativeTextExtractor
    from osii.search.lexical import build_bm25_index
    from osii.volume.models import ScanOptions
    from osii.volume.store import VolumeStore

    assets = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[3]
    pdf = source / FILENAME
    pdf.write_bytes((assets / "scripts" / "demo-data" / FILENAME).read_bytes())
    scan = source / SCAN_NAME
    with pymupdf.open(pdf) as document:
        document[5].get_pixmap(dpi=180).save(scan)
    doc = NativeTextExtractor().extract(source_path=pdf, data_volume_root=source.parent, osii_store=root)
    image = init_doc_context(scan, source.parent)
    initialize_bundle(osii_store=root, doc_ctx=image)
    build_bm25_index(root)
    name = "Cloud computing example"
    existing = next((item for item in list_collections(root) if item["name"] == name), None)
    collection = existing or create_collection(root, name=name)
    add_documents_to_collection(root, collection["id"], [doc["file_id"]])

    inventory = VolumeStore(root / "state" / "inventory.sqlite3")
    inventory.initialize()
    saved = inventory.register_source(source, "Example documents")
    if not inventory.source_scans(saved["id"]):
        inventory.new_scan(saved["id"], ScanOptions(), desktop=True)
    return {"document": doc["file_id"], "scan": image["file_id"], "collection": collection["id"]}
