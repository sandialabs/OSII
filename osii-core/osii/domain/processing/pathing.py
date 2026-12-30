from pathlib import Path

from osii.domain.storage.filesystem import resolve_path


def path_within(base: Path, candidate: Path) -> bool:
    try:
        resolve_path(candidate).relative_to(resolve_path(base))
        return True
    except Exception:
        return False


def display_rel(path: Path, shared_root: Path, upload_root: Path) -> str:
    """Label a resolved source without reopening the configured roots."""
    p = resolve_path(path)
    if p.is_relative_to(shared_root):
        return f"{shared_root.name}/{p.relative_to(shared_root).as_posix()}" if p != shared_root else shared_root.name
    if p.is_relative_to(upload_root):
        return f"Uploads/{p.relative_to(upload_root).as_posix()}" if p != upload_root else "Uploads"
    return p.as_posix()


def source_relpath(path: Path, data_volume_root: Path) -> str:
    """Keep legacy volume paths and distinguish explicitly selected external sources."""
    source = resolve_path(path)
    try:
        return source.relative_to(data_volume_root).as_posix()
    except ValueError:
        # A basename alone collides when two selected folders contain report.pdf.
        # Keep the original hierarchy; the absolute location is a separate hint.
        return external_catalog_path(source)


def external_catalog_path(path: Path) -> str:
    """Encode an absolute path in the external catalog namespace."""
    return "external/" + path.as_posix().replace(":", "").lstrip("/")


def derive_osii_base(source_path: Path, data_volume_root: Path, osii_root: Path) -> Path:
    src = source_path.resolve()
    rel = src.relative_to(data_volume_root.resolve())
    return osii_root.resolve() / rel.parent / src.stem


def derive_text_artifact_path(source_path: Path, data_volume_root: Path, osii_root: Path) -> Path:
    return derive_osii_base(source_path, data_volume_root, osii_root).with_suffix(".txt")


def derive_datacard_path(source_path: Path, data_volume_root: Path, osii_root: Path) -> Path:
    return derive_osii_base(source_path, data_volume_root, osii_root).with_suffix(".osii")
