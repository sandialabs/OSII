"""One source policy for discovery, processing and the derived library catalog."""

from hashlib import sha256
from pathlib import Path
import re
import tomllib


def _rules():
    with Path(__file__).with_name("source_exclusions.toml").open("rb") as stream:
        rules = tomllib.load(stream)
    for group in ("names", "prefixes", "suffixes"):
        entries = rules[group]
        if not isinstance(entries, list) or not all(isinstance(item, str) and item.strip() for item in entries):
            raise ValueError(f"Expected nonempty file names in source_exclusions.toml [{group}]")
        yield tuple(item.casefold() for item in entries)


_NAMES, _PREFIXES, _SUFFIXES = _rules()
SYSTEM_NAMES = frozenset(_NAMES)
_RESERVED = (".osii", ".osii.zip", "-osii-sidecar.zip")
_COPY = re.compile(r"(?:\.osii|-osii-sidecar)(?: \(\d+\)| \d+)\.zip$")
POLICY_ID = sha256(repr((_RESERVED, _COPY.pattern, _NAMES, _PREFIXES, _SUFFIXES)).encode()).hexdigest()
EXCLUDED_MESSAGE = "Choose an original document. OSII storage, sidecars and system files are excluded from intake."


def system_file(name: str | None) -> bool:
    key = (name or "").casefold()
    return (
        key == "osii-package.json" or key.endswith(_RESERVED)
        or (key.endswith(".zip") and bool(_COPY.search(key)))
        or key in SYSTEM_NAMES or key.startswith(_PREFIXES) or key.endswith(_SUFFIXES)
    )


def excluded_source(path: str | Path, managed: tuple[Path, ...] = ()) -> bool:
    """Check recorded paths from either platform without contacting the source drive."""
    if managed and any(Path(path).is_relative_to(root) for root in managed):
        return True
    parts = re.split(r"[/\\]", str(path).rstrip("/\\"))
    return any(system_file(part) for part in parts)


def managed_roots(store: Path) -> tuple[Path, ...]:
    # Explicit roots can have arbitrary names. Originals and uploads may be
    # siblings of the store, so never reserve the entire runtime directory.
    from osii.configuration import config_directory

    return store, config_directory()
