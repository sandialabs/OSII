"""See where the in-process native reader saves a PDF's text."""

from pathlib import Path
from tempfile import TemporaryDirectory

from osii.extraction.native_text_extractor import NativeTextExtractor

pdf = Path(__file__).resolve().parents[3] / "scripts/demo-data/nist-cloud-computing.pdf"

# Put the result in a temporary sidecar, not beside the original.
with TemporaryDirectory() as folder:
    store = Path(folder) / ".osii"
    result = NativeTextExtractor().extract(
        source_path=pdf, data_volume_root=pdf.parent, osii_store=store
    )
    document = store / result["osii_rel"]
    for path in sorted(document.iterdir()):
        print(path.name)
    print((document / "text.txt").read_text(encoding="utf-8")[:200])
