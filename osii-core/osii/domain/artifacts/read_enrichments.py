from __future__ import annotations

from functools import partial
from pathlib import Path

from osii.domain.storage.filesystem import filesystem_path
import json

from osii.domain.storage.store import (
    collection_enrichments_dir,
    folder_enrichments_dir,
    object_enrichments_dir,
    root_enrichments_dir,
)
from osii.domain.artifacts.products import delete_product, list_product_paths, read_product, validate_scope
from osii.domain.scopes.scopes import normalize_scope_type
from osii.domain.read.sidecar import SidecarLibraryReader


def _list_enrichment_dir(root: Path, path: Path, rel_prefix: str) -> list[dict]:
    items = []
    disk = filesystem_path(path)
    children = {child.name: path / child.name for child in disk.iterdir()} if disk.is_dir() else {}
    virtual = {}
    for product in list_product_paths(root, path, recursive=True):
        parts = product.relative_to(path).parts
        children.setdefault(parts[0], path / parts[0])
        if len(parts) > 1:
            virtual.setdefault(parts[0], set()).add(parts[1])
    for child in sorted(children.values(), key=lambda p: p.name.lower()):
        if child.name.startswith("."):
            continue
        disk_child = filesystem_path(child)
        if disk_child.is_symlink():
            continue
        if disk_child.is_dir() or child.name in virtual:
            files = []
            names = {sub.name for sub in disk_child.iterdir()} if disk_child.is_dir() else set()
            names.update(virtual.get(child.name, ()))
            for name in sorted(names, key=str.lower):
                sub = child / name
                if sub.name.startswith(".") or filesystem_path(sub).is_symlink():
                    continue
                files.append(
                    {
                        "name": sub.name,
                        "relpath": f"{rel_prefix}/{child.name}/{sub.name}",
                        "is_dir": filesystem_path(sub).is_dir(),
                    }
                )
            items.append(
                {
                    "name": child.name,
                    "kind": "bundle",
                    "relpath": f"{rel_prefix}/{child.name}",
                    "files": files,
                }
            )
        else:
            item = {
                "name": child.name,
                "kind": "file",
                "relpath": f"{rel_prefix}/{child.name}",
            }
            if child.suffix == ".json" and not child.name.endswith(".meta.json"):
                payload = read_product(root, child)["data"]
                if payload is None:
                    continue
                if isinstance(payload, dict):
                    artifact_type = payload.get("artifact_type")
                    title = payload.get("title")
                    if isinstance(artifact_type, str):
                        item["artifact_type"] = artifact_type
                    if isinstance(title, str):
                        item["title"] = title
            items.append(item)

    return items


def list_scope_enrichments(osii_root: Path, scope: dict) -> list[dict]:
    scope = validate_scope(scope)
    scope_type = normalize_scope_type(scope.get("scope_type") or scope.get("type"))

    if scope_type == "object":
        file_id = scope["file_id"]
        return _list_enrichment_dir(
            osii_root,
            object_enrichments_dir(osii_root, file_id),
            f"objects/{file_id}/enrichments",
        )

    if scope_type == "folder":
        folder_id = scope["folder_id"]
        return _list_enrichment_dir(
            osii_root,
            folder_enrichments_dir(osii_root, folder_id),
            f"folders/folder-{folder_id}.enrichments",
        )

    if scope_type == "collection":
        collection_id = scope["collection_id"]
        return _list_enrichment_dir(
            osii_root,
            collection_enrichments_dir(osii_root, collection_id),
            f"collections/{collection_id}/enrichments",
        )

    if scope_type == "root":
        return _list_enrichment_dir(
            osii_root,
            root_enrichments_dir(osii_root),
            "enrichments",
        )

    raise ValueError(f"Unsupported scope type: {scope_type}")


def get_object_enrichment_payload(osii_root: Path, file_id: str, filename: str) -> dict | None:
    reader = SidecarLibraryReader(osii_root, product_reader=partial(read_product, osii_root))
    # Existing HTTP responses retain their full-payload behavior; new callers
    # get the reader's bounded default unless they opt out explicitly.
    artifact = reader.get_artifact(file_id, f"enrichments/{filename}", max_bytes=None)
    if artifact is None:
        return None
    data = json.loads(artifact.data)

    return {
        "file_id": file_id,
        "filename": filename,
        "relpath": f"objects/{file_id}/enrichments/{filename}",
        "data": data,
    }


def get_scope_enrichment_payload(osii_root: Path, scope: dict, filename: str) -> dict | None:
    scope = validate_scope(scope)
    scope_type = normalize_scope_type(scope.get("scope_type") or scope.get("type"))
    if Path(filename).name != filename:
        raise ValueError("filename must not contain a path")

    if scope_type == "object":
        base_dir = object_enrichments_dir(osii_root, scope["file_id"])
        scope_id = scope["file_id"]
        rel_prefix = f"objects/{scope_id}/enrichments"
    elif scope_type == "folder":
        base_dir = folder_enrichments_dir(osii_root, scope["folder_id"])
        scope_id = scope["folder_id"]
        rel_prefix = f"folders/folder-{scope_id}.enrichments"
    elif scope_type == "collection":
        base_dir = collection_enrichments_dir(osii_root, scope["collection_id"])
        scope_id = scope["collection_id"]
        rel_prefix = f"collections/{scope_id}/enrichments"
    elif scope_type == "root":
        base_dir = root_enrichments_dir(osii_root)
        scope_id = "root"
        rel_prefix = "enrichments"
    else:
        raise ValueError(f"Unsupported scope type: {scope_type}")

    if scope_type == "object":
        artifact = SidecarLibraryReader(osii_root, product_reader=partial(read_product, osii_root)).get_artifact(
            scope_id, f"enrichments/{filename}", max_bytes=None)
        data = json.loads(artifact.data) if artifact else None
    else:
        data = read_product(osii_root, base_dir / filename)["data"]
    if data is None:
        return None
    return {
        "scope_type": scope_type,
        "scope_id": scope_id,
        "filename": filename,
        "relpath": f"{rel_prefix}/{filename}",
        "data": data,
    }


def delete_scope_enrichment(osii_root: Path, scope: dict, filename: str) -> dict | None:
    """Delete one named derived artifact and its sidecar metadata, if present."""
    if Path(filename).name != filename or not filename.endswith(".json") or filename.endswith(".meta.json"):
        raise ValueError("filename must name one JSON enrichment artifact")
    existing = get_scope_enrichment_payload(osii_root, scope, filename)
    if existing is None:
        return None
    data_path = osii_root / existing["relpath"]
    metadata_path = data_path.with_name(f"{data_path.stem}.meta.json")
    delete_product(osii_root, data_path)
    metadata_deleted = False
    if metadata_path.is_file():
        metadata_path.unlink()
        metadata_deleted = True
    return {
        "scope_type": existing["scope_type"],
        "scope_id": existing["scope_id"],
        "filename": filename,
        "deleted": True,
        "metadata_deleted": metadata_deleted,
    }
