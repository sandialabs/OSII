"""Read Office's saved preview image without starting Office or extracting a ZIP."""

from pathlib import Path
from zipfile import BadZipFile, ZipFile
from zlib import error as DecompressionError

from osii.domain.storage.filesystem import filesystem_path


OFFICE_EXTENSIONS = {
    ".docx", ".docm", ".dotx", ".dotm", ".pptx", ".pptm", ".ppsx", ".ppsm",
    ".potx", ".potm", ".xlsx", ".xlsm", ".xltx", ".xltm", ".xlsb",
}
MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024
_IMAGE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


def office_thumbnail(path: Path) -> tuple[bytes, str] | None:
    if path.suffix.lower() not in OFFICE_EXTENSIONS:
        return None
    try:
        with ZipFile(filesystem_path(path)) as archive:
            for extension in ("jpeg", "jpg", "png", "gif"):
                try:
                    info = archive.getinfo(f"docProps/thumbnail.{extension}")
                except KeyError:
                    continue
                if info.file_size > MAX_THUMBNAIL_BYTES or info.compress_size > MAX_THUMBNAIL_BYTES:
                    continue
                with archive.open(info) as thumbnail:
                    data = thumbnail.read(MAX_THUMBNAIL_BYTES + 1)
                if len(data) > MAX_THUMBNAIL_BYTES:
                    continue
                for signature, media_type in _IMAGE_SIGNATURES:
                    if data.startswith(signature):
                        return data, media_type
    except (OSError, BadZipFile, DecompressionError, RuntimeError, NotImplementedError, EOFError):
        pass
    return None
