"""Versioned text products. Canonical evidence remains in text representations.

SQLite is the commit point. Existing product files are compatibility views;
older history manifests remain readable until the product is next written.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
import base64
import hashlib
import json
import os
from pathlib import Path
import uuid

from osii.domain.storage.atomic import atomic_write_text
from osii.domain.storage.filesystem import display_path, filesystem_path, path_length_help, resolve_path
from osii.domain.storage import product_history

_PROVENANCE = ContextVar("product_provenance", default={})


@contextmanager
def product_provenance(value: dict):
    token = _PROVENANCE.set(value)
    try:
        yield
    finally:
        _PROVENANCE.reset(token)


def current_product_provenance() -> dict:
    """Core orchestration metadata, without introducing a global job context."""
    return dict(_PROVENANCE.get())


def artifact_metadata(metadata: dict | None) -> dict:
    provenance = _PROVENANCE.get()
    return {**(metadata or {}), **({"provenance": provenance} if provenance else {})}


@contextmanager
def _lock(root: Path):
    path = filesystem_path(root / "state" / "products.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            # Reading byte zero fails while another handle holds the Windows lock.
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def validate_scope(scope: dict) -> dict:
    if not isinstance(scope, dict):
        raise ValueError("Scope must be an object")
    kind = scope.get("scope_type") or scope.get("type")
    if not isinstance(kind, str):
        raise ValueError("Choose a document, folder, collection, or library.")
    key = {
        "object": "file_id",
        "folder": "folder_id",
        "collection": "collection_id",
        "root": None,
    }.get(kind)
    if kind not in {"object", "folder", "collection", "root"}:
        raise ValueError("Choose a document, folder, collection, or library.")
    if key:
        value = scope.get(key)
        if (
            not isinstance(value, str)
            or not value
            or value in {".", ".."}
            or any(c in value for c in "/\\\0")
        ):
            raise ValueError(f"Invalid {key}")
    return {"scope_type": kind, **({key: scope[key]} if key else {})}


def product_path(
    root: Path, scope: dict, filename: str, family: str = "enrichment"
) -> Path:
    from .enrichment_artifacts import _scope_enrichment_dir

    scope = validate_scope(scope)
    if family == "synthesis":
        from osii.domain.storage import store

        kind = scope["scope_type"]
        identity = (
            scope.get("file_id") or scope.get("folder_id") or scope.get("collection_id")
        )
        if filename == "current" and kind != "collection":
            function = getattr(store, f"{kind}_synth_text_path")
            path = function(root) if kind == "root" else function(root, identity)
        else:
            if (
                not filename.endswith(".txt")
                or Path(filename).name != filename
                or "\\" in filename
            ):
                raise ValueError("Choose one synthesis text product")
            function = getattr(store, f"{kind}_syntheses_dir")
            directory = function(root) if kind == "root" else function(root, identity)
            path = directory / filename
        if not resolve_path(path).is_relative_to(resolve_path(root)) or filesystem_path(path).is_symlink():
            raise ValueError("Product must remain inside the local store")
        return path
    if family != "enrichment":
        raise ValueError("Unknown product family")
    relative = Path(filename)
    if (
        not filename
        or relative.is_absolute()
        or "\\" in filename
        or any(part.startswith(".") for part in relative.parts)
        or relative.suffix not in {".json", ".txt", ".md"}
        or filename.endswith(".meta.json")
    ):
        raise ValueError("Choose one JSON, text, or Markdown product inside this scope")
    base = _scope_enrichment_dir(root, scope)[1]
    path = base / relative
    if (
        not resolve_path(path).is_relative_to(resolve_path(base))
        or not resolve_path(path).is_relative_to(resolve_path(root))
        or filesystem_path(path).is_symlink()
    ):
        raise ValueError("Product must remain inside this scope's local store")
    return path


def _legacy_directories(path: Path) -> tuple[Path, Path]:
    history = path.parent / ".history"
    digest = hashlib.sha256(path.name.encode()).digest()
    compact = base64.b32encode(digest).decode().rstrip("=").lower()
    return history / digest.hex(), history / compact


def _directory(path: Path) -> Path:
    legacy, compact = _legacy_directories(path)
    return legacy if filesystem_path(legacy).is_dir() else compact


def remove_legacy_history(path: Path) -> None:
    for directory in _legacy_directories(path):
        filesystem_path(directory / "manifest.json").unlink(missing_ok=True)


def list_product_paths(root: Path, directory: Path, *, recursive: bool = False) -> list[Path]:
    entries = product_history.directory_entries(root, directory, recursive=recursive)
    pattern = "**/.history/*/manifest.json" if recursive else ".history/*/manifest.json"
    for manifest_path in filesystem_path(directory).glob(pattern):
        try:
            manifest = _read(manifest_path)
        except (OSError, ValueError):
            continue  # A broken legacy product must not hide other products in the listing.
        name = manifest.get("filename") if isinstance(manifest, dict) else None
        if isinstance(name, str) and Path(name).name == name and "\\" not in name:
            path = display_path(manifest_path.parents[2]) / name
            entries.setdefault(path, bool(manifest.get("current")))
    return [path for path, active in entries.items() if active]


def portable_history_files(root: Path, directory: Path | None = None) -> dict[str, bytes]:
    """Project database records into the existing portable archive format."""
    return {
        (_directory(path) / "manifest.json").relative_to(root).as_posix():
        json.dumps(manifest, ensure_ascii=False).encode("utf-8")
        for path, manifest in product_history.export_manifests(root, directory).items()
    }


def _read(path: Path):
    path = filesystem_path(path)
    if not path.is_file():
        return None
    if path.suffix == ".txt":
        return {
            "artifact_type": "text",
            "title": "Summary",
            "text": path.read_text(encoding="utf-8"),
        }
    if path.suffix == ".md":
        return {
            "artifact_type": "wiki_markdown",
            "title": path.stem,
            "markdown": path.read_text(encoding="utf-8"),
            "citations": [],
        }
    return json.loads(path.read_text(encoding="utf-8"))


def _legacy(path: Path) -> dict:
    data = _read(path)
    if data is None:
        return {"current": None, "revisions": []}
    revision = (
        "legacy-"
        + hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    )
    return {
        "current": revision,
        "revisions": [
            {
                "id": revision,
                "origin": "imported",
                "created_at": None,
                "data": data,
                "provenance": {},
            }
        ],
    }


def _load(root: Path, path: Path) -> dict:
    manifest = product_history.load_manifest(root, path)
    if manifest is None:
        manifest = _read(_directory(path) / "manifest.json")
    if manifest is None:
        return _legacy(path)
    raw = _read(path)
    # Portable sidecars may be edited by an external harness. A payload absent
    # from history is an untracked human revision, never silently discarded.
    # An older known payload is a lagging compatibility view after interruption;
    # the committed manifest remains authoritative in that case.
    if (
        raw is not None
        and manifest["current"]
        and not any(
            (
                r["data"].get("text") == raw.get("text")
                if path.suffix == ".txt"
                else r["data"].get("markdown") == raw.get("markdown")
                if path.suffix == ".md"
                else r["data"] == raw
            )
            for r in manifest["revisions"]
        )
    ):
        identity = (
            "external-"
            + hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()
        )
        manifest["revisions"].append(
            {
                "id": identity,
                "origin": "human",
                "created_at": None,
                "data": raw,
                "provenance": {},
                "parent": manifest["current"],
                "grounding_needs_review": True,
            }
        )
        manifest["current"] = identity
    return manifest


def read_product(root: Path, path: Path) -> dict:
    manifest = _load(root, path)
    active = next(
        (r for r in manifest["revisions"] if r["id"] == manifest["current"]), None
    )
    return {
        "current": manifest["current"],
        "data": active["data"] if active else None,
        "revisions": manifest["revisions"],
    }


def _commit(root: Path, path: Path, manifest: dict, *, write_compatibility: bool = True):
    manifest["filename"] = path.name
    product_history.save_manifest(root, path, manifest)
    if not write_compatibility:
        return
    current = next(
        (r for r in manifest["revisions"] if r["id"] == manifest["current"]), None
    )
    try:
        if current:
            data = current["data"]
            content = (
                data["text"]
                if path.suffix == ".txt"
                else data["markdown"]
                if path.suffix == ".md"
                else json.dumps(data, indent=2, ensure_ascii=False)
            )
            atomic_write_text(path, content)
        else:
            filesystem_path(path).unlink(missing_ok=True)
    except OSError as exc:
        # The canonical revision is committed. A projection that exceeds a
        # platform path limit can be omitted; Core still serves it from SQLite.
        if not path_length_help(exc):
            raise


def check_input_product(root: Path, scope: dict, selection: dict) -> dict:
    path = product_path(root, scope, selection["filename"])
    current = read_product(root, path)
    if not current["current"] or current["current"] != selection["revision"]:
        raise ValueError("The selected table changed or was removed. Choose the current table and run again.")
    return current


def publish_product(
    root: Path,
    path: Path,
    data: dict,
    *,
    origin: str = "generated",
    expected: str | None = None,
    check_expected: bool = False,
    generation_parents: dict[str, str | None] | None = None,
) -> dict:
    with _lock(root):
        manifest = _load(root, path)
        current = next(
            (r for r in manifest["revisions"] if r["id"] == manifest["current"]), None
        )
        if check_expected and manifest["current"] != expected:
            raise FileExistsError(
                "This product changed. Your draft is preserved; compare the latest revision before saving."
            )
        provenance = (
            current.get("provenance", {})
            if origin == "human" and current
            else _PROVENANCE.get()
        )
        # Publishing after a worker restart is idempotent for a completed output.
        previous = next(
            (
                r
                for r in manifest["revisions"]
                if origin == "generated"
                and (provenance.get("commit_id") or provenance.get("run_id"))
                and (
                    r.get("provenance", {}).get("commit_id") == provenance["commit_id"]
                    if provenance.get("commit_id") else
                    r.get("provenance", {}).get("run_id") == provenance["run_id"]
                )
                and r["origin"] == origin
            ),
            None,
        )
        if previous:
            if provenance.get("commit_id") and (previous["data"] != data or
                previous.get("provenance", {}).get("commit_fingerprint") != provenance.get("commit_fingerprint")):
                from osii.domain.storage.commits import CommitConflict
                raise CommitConflict("Processing commit already saved different product data")
            _commit(root, path, manifest)  # Repair a lagging/missing compatibility view.
            return previous
        if origin == "generated" and provenance.get("input_product"):
            check_input_product(root, provenance["scope"], provenance["input_product"])
        revision = {
            "id": uuid.uuid4().hex,
            "origin": origin,
            "created_at": datetime.now(UTC).isoformat(),
            "data": data,
            "provenance": provenance,
            "parent": manifest["current"] if generation_parents is None else generation_parents.get(path.name),
            "grounding_needs_review": origin == "human",
        }
        manifest["revisions"].append(revision)
        # Human edits stay visible. Regeneration creates a candidate for review.
        if origin != "generated" or not current or (
            current["origin"] != "human" and
            (generation_parents is None or generation_parents.get(path.name) == manifest["current"])
        ):
            manifest["current"] = revision["id"]
        _commit(root, path, manifest)
        return revision


def write_artifact(root: Path, path: Path, data):
    publish_product(root, path, data)


def edit_product(
    root: Path, scope: dict, filename: str, markdown: str, expected: str
) -> dict:
    path = product_path(root, scope, filename)
    current = read_product(root, path)
    if (
        not isinstance(current["data"], dict)
        or current["data"].get("artifact_type") != "wiki_markdown"
    ):
        raise ValueError("This product is not an editable wiki.")
    data = {**current["data"], "markdown": markdown}
    # Keep citations as provenance; a changed human passage is not automatically grounded.
    from osii.domain.storage.authoring import ProductRef
    from osii.domain.storage.sidecar_authoring import SidecarProductAuthoring
    SidecarProductAuthoring(root).save(ProductRef.from_scope(scope, filename), data,
        expected_revision=expected, activate=True)
    return read_product(root, path)


def activate_product(
    root: Path,
    scope: dict,
    filename: str,
    revision: str,
    expected: str,
    family: str = "enrichment",
) -> dict:
    path = product_path(root, scope, filename, family)
    from osii.domain.storage.authoring import ProductRef
    from osii.domain.storage.sidecar_authoring import SidecarProductAuthoring
    try:
        SidecarProductAuthoring(root).activate(ProductRef.from_scope(scope, filename, family),
            revision, expected_revision=expected)
    except KeyError as exc:
        raise ValueError("Revision not found") from exc
    return read_product(root, path)


def delete_product(root: Path, path: Path):
    with _lock(root):
        manifest = _load(root, path)
        manifest["current"] = None
        _commit(root, path, manifest)


def product_input_state(root: Path, scope: dict, history: dict) -> str:
    from osii.domain.artifacts.text_representations import (
        get_preferred_text_representation,
    )
    from osii.domain.scopes.membership import list_scope_file_ids

    current = next(
        (r for r in history["revisions"] if r["id"] == history["current"]), None
    )
    if not current:
        return "unknown"
    provenance = current.get("provenance") or {}
    if selection := provenance.get("input_product"):
        try:
            check_input_product(root, scope, selection)
        except (KeyError, ValueError):
            return "stale"
        except OSError:
            return "unavailable"
        return "current"
    inputs = provenance.get("inputs")
    if not inputs:
        return "unknown"
    try:
        target = validate_scope(scope)
        selection = (provenance.get("scope") or {}).get("selection")
        if selection and target["scope_type"] == "root":
            target["selection"] = selection
        if set(provenance.get("member_ids", [])) != set(list_scope_file_ids(root, target)):
            return "stale"
        for item in inputs:
            preferred = get_preferred_text_representation(root, item["file_id"])
            if provenance.get('batch_run_id') and item.get('source_sha256') is None and not preferred:
                continue
            if not preferred or hashlib.sha256(
                preferred["text"].encode()
            ).hexdigest() != item.get("source_sha256"):
                return "stale"
    except (OSError, ValueError):
        return "unavailable"
    return "current"


def write_text_product(root: Path, path: Path, text: str):
    publish_product(
        root, path, {"artifact_type": "text", "title": "Summary", "text": text}
    )


def edit_product_data(
    root: Path,
    scope: dict,
    filename: str,
    data,
    expected: str,
    family: str = "enrichment",
) -> dict:
    path = product_path(root, scope, filename, family)
    history = read_product(root, path)
    if history["data"] is None:
        raise ValueError("Product not found")
    if path.suffix == ".txt":
        if not isinstance(data, dict) or not isinstance(data.get("text"), str):
            raise ValueError("A summary requires text")
        data = {**history["data"], "text": data["text"]}
    from osii.domain.storage.authoring import ProductRef
    from osii.domain.storage.sidecar_authoring import SidecarProductAuthoring
    SidecarProductAuthoring(root).save(ProductRef.from_scope(scope, filename, family), data,
        expected_revision=expected, activate=True)
    return read_product(root, path)


def list_editable_products(root: Path, scope: dict) -> list[dict]:
    from osii.domain.storage import store

    scope = validate_scope(scope)
    products = []
    from .read_enrichments import list_scope_enrichments

    names = []
    for item in list_scope_enrichments(root, scope):
        if item["kind"] == "file":
            names.append(item["name"])
        elif item["kind"] == "bundle":
            names.extend(
                f"{item['name']}/{entry['name']}"
                for entry in item["files"]
                if not entry["is_dir"]
            )
    for name in names:
        if (
            Path(name).suffix not in {".json", ".txt", ".md"}
            or name.endswith(".meta.json")
            or any(part.startswith(".") for part in Path(name).parts)
        ):
            continue
        path = product_path(root, scope, name)
        history = read_product(root, path)
        data = history["data"]
        if data is not None:
            current = next(r for r in history["revisions"] if r["id"] == history["current"])
            provenance = current.get("provenance") or {}
            details = {}
            if isinstance(data, dict) and data.get("artifact_type") == "table":
                details = {
                    "revision": history["current"],
                    "columns": [
                        {"key": col["key"], "label": col.get("label") or col["key"]}
                        for col in data.get("columns") or []
                        if isinstance(col, dict) and isinstance(col.get("key"), str)
                    ],
                    "row_count": len(data["rows"]) if isinstance(data.get("rows"), list) else 0,
                }
            products.append(
                {
                    "family": "enrichment",
                    "filename": name,
                    **details,
                    **{key: provenance[key] for key in ("operation", "tool") if provenance.get(key)},
                    "title": data.get("title", name)
                    if isinstance(data, dict)
                    else name,
                    "artifact_type": data.get("artifact_type")
                    if isinstance(data, dict)
                    else None,
                }
            )
    kind = scope["scope_type"]
    identity = (
        scope.get("file_id") or scope.get("folder_id") or scope.get("collection_id")
    )
    directory_fn = getattr(store, f"{kind}_syntheses_dir")
    directory = directory_fn(root) if kind == "root" else directory_fn(root, identity)
    names = {path.name for path in filesystem_path(directory).glob("*.txt")}
    names.update(path.name for path in list_product_paths(root, directory) if path.suffix == ".txt")
    names = sorted(
        name
        for name in names
        if read_product(root, product_path(root, scope, name, "synthesis"))["data"]
        is not None
    )
    if kind != "collection":
        path = product_path(root, scope, "current", "synthesis")
        if read_product(root, path)["data"] is not None:
            names.insert(0, "current")
    products.extend(
        {
            "family": "synthesis",
            "filename": name,
            "title": "Current summary"
            if name == "current"
            else name.removesuffix(".txt"),
            "artifact_type": "text",
        }
        for name in names
    )
    return products
