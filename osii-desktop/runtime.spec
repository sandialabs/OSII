"""One-folder runtime. Build from the monorepo root on the target OS."""
from pathlib import Path
from osii.rag.strategies.profiles import STRATEGY_SOURCE
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

root = Path(SPECPATH).parent
payload = root / "osii-desktop" / "resources"
services = ["osii_local_extractor", "osii_local_tesseract", "osii_local_synthesizer",
            "osii_local_embedder", "osii_local_enricher", "osii_model_provider_bridge"]
hidden = collect_submodules("osii") + collect_submodules("uvicorn")
hidden.append("osii_embeddinggemma.main")
for service in services:
    hidden += collect_submodules(service)
data = collect_data_files("osii") + collect_data_files("bm25s")
# The strategy guide displays these specific source files beside its traces.
for filename, _ in STRATEGY_SOURCE.values():
    data.append((str(root / "osii-core" / "osii" / filename), str(Path("osii") / Path(filename).parent)))
for file in ("nist-cloud-computing.pdf", "README.md"):
    data.append((str(root / "scripts" / "demo-data" / file), "scripts/demo-data"))
for package in ("osii", "jsonschema", "jsonschema_specifications", "referencing", "tqdm"):
    data += copy_metadata(package)
data.append((str(payload / "ocr"), "ocr"))
data.append((str(payload / "embedding"), "embedding"))
if (root / "osii-core" / "config").is_dir():
    data.append((str(root / "osii-core" / "config"), "config"))
if (payload / "dashboard").is_dir():
    data.append((str(payload / "dashboard"), "dashboard"))
data.append((str(payload / "release.json"), "."))
data.append((str(payload / "THIRD_PARTY_NOTICES.txt"), "."))

a = Analysis([str(root / "scripts" / "standalone_runtime.py")],
    pathex=[str(root / "osii-core"), str(root / "osii-processor-modules" / "embeddinggemma")],
    binaries=[], datas=data, hiddenimports=hidden,
    excludes=["pytest", "IPython", "tkinter", "haystack", "torch", "cv2", "sqlalchemy", "psycopg", "PIL"],
    noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="osii-runtime",
          # Keep pipe stdio available while hiding consoles owned by spawned helpers.
          debug=False, strip=False, upx=False, console=True, hide_console="hide-early")
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="osii-runtime")
