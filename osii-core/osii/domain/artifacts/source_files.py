from __future__ import annotations

from pathlib import Path

from osii.domain.read.docs import get_doc_meta
from osii.domain.storage.filesystem import filesystem_path
from osii.domain.storage.ids import compute_file_id


def _existing_file_within(root: Path, relative_path: str) -> Path | None:
    root = filesystem_path(root).resolve()
    candidate = (root / relative_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    if candidate.exists() and candidate.is_file():
        return candidate
    return None


def _resolve_from_root(root: Path, source_relpath: str) -> Path | None:
    """Resolve both root-relative and data-volume-relative source paths."""
    normalized_root = root.resolve()
    root_prefix = f"{normalized_root.name}/"

    # Processing records paths relative to the parent data volume, so a file
    # under `/data/source` is normally stored as `source/path/to/file.pdf`.
    if source_relpath.startswith(root_prefix):
        candidate = _existing_file_within(
            normalized_root,
            source_relpath[len(root_prefix) :],
        )
        if candidate is not None:
            return candidate

    # Preserve compatibility with stores that recorded paths directly
    # relative to the configured source or upload root.
    return _existing_file_within(normalized_root, source_relpath)


def get_source_file_path(
    osii_root: Path,
    shared_volume_root: Path,
    upload_root: Path,
    file_id: str,
) -> Path | None:
    meta = get_doc_meta(osii_root, file_id)
    if meta is None:
        return None

    source_relpath = (meta.get("file", {}) or {}).get("source_relpath")
    if not source_relpath:
        return None

    source_relpath = str(source_relpath).replace("\\", "/").strip("/")

    source_hint = (meta.get("meta", {}) or {}).get("source_path")

    def from_hint() -> Path | None:
        if source_hint:
            candidate = filesystem_path(Path(source_hint))
            try:
                if candidate.is_file() and compute_file_id(candidate) == file_id:
                    return candidate
            except OSError:
                pass
        return None

    # An explicit external source must not probe an unrelated share. Check
    # recorded local originals first when they are outside the startup root.
    if source_relpath.startswith("external/"):
        return from_hint()
    tried_hint = bool(source_hint and not Path(source_hint).is_relative_to(shared_volume_root))
    if tried_hint and (candidate := from_hint()) is not None:
        return candidate
    roots = (shared_volume_root, upload_root)
    if source_relpath.startswith(f"{upload_root.name}/"):
        roots = (upload_root, shared_volume_root)
    for root in roots:
        try:
            candidate = _resolve_from_root(root, source_relpath)
        except OSError:
            continue
        if candidate is not None:
            return candidate

    return None if tried_hint else from_hint()
