import errno
import hashlib
import os
from pathlib import Path
from zipfile import ZipFile

import pytest

from osii.domain.artifacts.office_thumbnails import MAX_THUMBNAIL_BYTES, office_thumbnail
from osii.domain.artifacts.products import _directory
from osii.domain.processing.intake import expand_queue_to_files
from osii.domain.processing.source_access import resolve_intake_path
from osii.domain.storage.atomic import atomic_write_text
from osii.domain.storage.filesystem import (
    filesystem_path,
    path_length_help,
    windows_display_path,
    windows_extended_path,
)
from osii.domain.storage.ids import compute_file_id


@pytest.mark.parametrize(("original", "extended"), [
    (r"C:\My files\report.txt", r"\\?\C:\My files\report.txt"),
    (r"\\server\share\My files\report.txt", r"\\?\UNC\server\share\My files\report.txt"),
])
def test_windows_paths_round_trip_without_prefixing_twice(original, extended):
    assert windows_extended_path(original) == extended
    assert windows_extended_path(extended) == extended
    assert windows_display_path(extended) == original
    assert windows_display_path(original) == original


def test_only_path_length_errors_get_path_length_help():
    assert "retry this stage" in path_length_help(OSError(errno.ENAMETOOLONG, "too long"))
    assert path_length_help(FileNotFoundError(errno.ENOENT, "missing")) is None
    assert path_length_help(PermissionError(errno.EACCES, "access denied")) is None


def test_atomic_write_budget_does_not_depend_on_target_filename(tmp_path):
    target = tmp_path / ("x" * 240 + ".txt")
    atomic_write_text(target, "before")
    atomic_write_text(target, "after")
    assert filesystem_path(target).read_text(encoding="utf-8") == "after"
    assert [path.name for path in filesystem_path(tmp_path).iterdir()] == [target.name]


def test_legacy_history_supports_both_hash_layouts(tmp_path):
    path = tmp_path / "summary.txt"
    compact = _directory(path)
    assert len(compact.name) == 52
    assert compact.name.islower()
    legacy = tmp_path / ".history" / hashlib.sha256(path.name.encode()).hexdigest()
    legacy.mkdir(parents=True)
    assert _directory(path) == legacy


@pytest.mark.skipif(os.name != "nt", reason="Requires the Windows filesystem API")
def test_windows_source_can_be_selected_and_hashed_past_max_path(tmp_path):
    root = tmp_path.resolve()
    directory = root / ("folder" * 16) / ("nested" * 16) / ("deep" * 24)
    file = directory / "report.txt"
    atomic_write_text(file, "test document")
    assert len(str(file)) > 260
    assert resolve_intake_path(str(file), root, root) == file
    selected, preview = expand_queue_to_files(
        [{"path": str(directory)}], False, [], [], False, None, None, root, root,
    )
    assert selected == [file]
    assert preview["available_files"][0]["path"] == str(file)
    assert compute_file_id(file) == "sha256-" + hashlib.sha256(b"test document").hexdigest()


@pytest.mark.parametrize("extension", ["pptx", "docx", "xlsx"])
def test_office_thumbnail_reads_only_a_bounded_raster_member(tmp_path, extension):
    path = tmp_path / f"document.{extension}"
    image = b"\xff\xd8\xffpreview"
    with ZipFile(path, "w") as archive:
        archive.writestr("docProps/thumbnail.jpeg", image)
    assert office_thumbnail(path) == (image, "image/jpeg")
    with ZipFile(path, "w") as archive:
        archive.writestr("docProps/thumbnail.jpeg", b"\xff\xd8\xff" + b"x" * MAX_THUMBNAIL_BYTES)
        archive.writestr("docProps/thumbnail.png", b"<svg/>")
    assert office_thumbnail(path) is None
    path.write_bytes(b"corrupt or missing package")
    assert office_thumbnail(path) is None
