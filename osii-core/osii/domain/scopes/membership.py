from __future__ import annotations

from pathlib import Path

from osii.domain.scopes.collections import list_collection_documents
from osii.domain.read.catalog import (load_files_catalog, load_folders_catalog,
    scan_files_catalog, scan_folders_catalog)
from osii.domain.read.folders import get_folder_manifest
from osii.domain.read.root import get_root_descriptor
from osii.domain.scopes.scopes import (
    SCOPE_COLLECTION,
    SCOPE_FOLDER,
    SCOPE_OBJECT,
    SCOPE_ROOT,
    normalize_scope_type,
)


def _normalize_relpath(value: str | None) -> str:
    return (value or "").strip().replace("\\", "/").strip("/")


def _folder_scope_match(source_relpath: str, folder_relpath: str, source_namespace: str = "") -> bool:
    folder_relpath = _normalize_relpath(folder_relpath)
    source_relpath = _normalize_relpath(source_relpath)

    if folder_relpath == "":
        return True

    if source_relpath == folder_relpath or source_relpath.startswith(folder_relpath + "/"):
        return True

    # Source identities include their storage namespace (current host intake
    # uses ``my_data/``; older libraries commonly use ``source/``), while
    # folder manifests are rooted inside that namespace. Keep the canonical
    # identity unchanged and compare the folder-relative portion here.
    namespace, separator, relative_path = source_relpath.partition("/")
    if separator and namespace in {"source", "my_data", "uploaded_data", source_namespace}:
        return relative_path == folder_relpath or relative_path.startswith(folder_relpath + "/")
    return False


def source_namespace(osii_root: Path) -> str:
    """Name of the configured source folder, the first segment of its relpaths."""
    descriptor = get_root_descriptor(osii_root) or {}
    source_path = str(descriptor.get("data_root", {}).get("container_path") or "")
    return Path(source_path.replace("\\", "/")).name


def _resolve_folder_relpath(osii_root: Path, folder_id: str, *, canonical: bool = False) -> str | None:
    for entry in (scan_folders_catalog if canonical else load_folders_catalog)(osii_root):
        if entry.get("folder_id") == folder_id:
            return _normalize_relpath(entry.get("path"))
    return None


def list_scope_file_ids(osii_root: Path, scope: dict, *, canonical: bool = False) -> list[str]:
    """Resolve membership; commit verification bypasses rebuildable catalogs."""
    scope_type = normalize_scope_type(scope.get("scope_type") or scope.get("type"))
    files = scan_files_catalog if canonical else load_files_catalog

    if scope_type == SCOPE_ROOT:
        if "selection" in scope:
            from osii.domain.scopes.sources import selection_ids
            return selection_ids(osii_root, scope["selection"])
        return [
            entry["file_id"]
            for entry in files(osii_root)
            if entry.get("file_id")
        ]

    if scope_type == SCOPE_OBJECT:
        file_id = (scope.get("file_id") or "").strip()
        return [file_id] if file_id else []

    if scope_type == SCOPE_COLLECTION:
        collection_id = (scope.get("collection_id") or "").strip()
        if not collection_id:
            return []
        if canonical:
            from osii.domain.scopes.collections import _read_members
            from osii.domain.file_visibility import excluded_source, system_file
            from osii.domain.read.docs import get_doc_meta

            members = []
            for row in _read_members(osii_root, collection_id):
                identifier = str(row["file_id"])
                file = (get_doc_meta(osii_root, identifier) or {}).get("file", {})
                if not excluded_source(file.get("source_relpath") or "") and not system_file(file.get("filename")):
                    members.append(identifier)
            return members
        return list_collection_documents(osii_root, collection_id)

    if scope_type == SCOPE_FOLDER:
        folder_id = (scope.get("folder_id") or "").strip()
        if not folder_id:
            return []

        folder_relpath = _resolve_folder_relpath(osii_root, folder_id, canonical=canonical)
        if folder_relpath is None:
            return []

        namespace = source_namespace(osii_root)
        results = []
        for entry in files(osii_root):
            file_id = entry.get("file_id")
            source_relpath = entry.get("source_relpath", "")
            if not file_id:
                continue
            if _folder_scope_match(source_relpath, folder_relpath, namespace):
                results.append(file_id)
        return results

    raise ValueError(f"Unsupported scope type: {scope_type}")
