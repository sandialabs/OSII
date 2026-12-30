"""Stable collection accents independent of names, folder paths and catalog order."""

from zlib import crc32


_ACCENTS = (
    "#6850A4", "#2563A6", "#007565", "#AE4B23", "#99416E",
    "#476A27", "#4C51A4", "#A13645", "#006F8C", "#926316",
)


def collection_color(identifier: str, *choices: str | None) -> str:
    """Prefer an explicit color, then any saved color, then the ID's palette entry."""
    for color in choices:
        if isinstance(color, str) and color.strip():
            return color
    return _ACCENTS[crc32(identifier.encode("utf-8")) % len(_ACCENTS)]
