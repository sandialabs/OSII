"""Keep Windows extended paths at filesystem boundaries, out of saved records."""

import errno
import os
from pathlib import Path, PureWindowsPath


_EXTENDED = "\\\\?\\"
_UNC = _EXTENDED + "UNC\\"


def windows_extended_path(path: str) -> str:
    if path.startswith((_EXTENDED, "\\\\.\\")):
        return path
    candidate = PureWindowsPath(path)
    if not candidate.is_absolute():
        raise ValueError("An extended Windows path must be absolute")
    normalized = str(candidate)
    if normalized.startswith("\\\\"):
        return _UNC + normalized[2:]
    return _EXTENDED + normalized


def windows_display_path(path: str) -> str:
    if path[:len(_UNC)].upper() == _UNC:
        return "\\\\" + path[len(_UNC):]
    if path.startswith(_EXTENDED) and PureWindowsPath(path[len(_EXTENDED):]).is_absolute():
        return path[len(_EXTENDED):]
    return path


def filesystem_path(path: Path) -> Path:
    if os.name != "nt":
        return path
    # abspath normalizes "." and ".." before applying Win32's literal prefix.
    return Path(windows_extended_path(os.path.abspath(path)))


def display_path(path: Path) -> Path:
    return Path(windows_display_path(str(path))) if os.name == "nt" else path


def resolve_path(path: Path) -> Path:
    return display_path(filesystem_path(path).resolve())


def path_length_help(exc: Exception) -> str | None:
    if not isinstance(exc, OSError) or (
        exc.errno != errno.ENAMETOOLONG and getattr(exc, "winerror", None) != 206
    ):
        return None
    return (
        "The filesystem rejected a path or filename as too long. "
        "For an original, use a shorter folder or filename. For OSII files, use "
        "a shorter local library path. After fixing it, retry this stage in Queue & activity."
    )
