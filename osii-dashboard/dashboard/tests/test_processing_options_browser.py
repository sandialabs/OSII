"""Real browser, API, queue and worker. No external providers or user data."""

from pathlib import Path
import shutil
import sys

import pymupdf
import pytest

from playwright.sync_api import expect

from osii.extraction.native_text_extractor import NativeTextExtractor
from test_local_browser import DASHBOARD, available_port, dashboard_page, isolated_library, running_process, running_server


def test_processing_options_trial_reopen_and_finish(isolated_library):
    root, source, env = isolated_library
    for i in range(8):
        path = source / f"notes-{i}.txt"
        path.write_text(f"Source {i}. Winter birds forage in forests. Forests provide shelter.", encoding="utf-8")
        NativeTextExtractor().extract(source_path=path, data_volume_root=source.parent,
                                      osii_store=Path(env["OSII_ROOT"]))
    with (
        running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env),
        dashboard_page(isolated_library, "processing-options") as page,
    ):
        def button(name):
            return page.get_by_role("button", name=name, exact=True)
        def panel():
            return page.get_by_role("dialog", name="Processing options")

        page.goto("/files")
        button("Processing options").click()
        panel().get_by_text("Keyword frequencies", exact=True).click()
        button("Review files").click()
        expect(panel().get_by_text("8 files selected")).to_be_visible()
        button("Try 5 first").click()
        expect(panel().get_by_role("listitem")).to_have_count(5)
        button("Queue 5 files").click()
        expect(panel().get_by_text("Trial · done · 5 / 5")).to_be_visible(timeout=20000)
        expect(panel().get_by_text("Before", exact=True)).to_be_visible()
        expect(panel().get_by_text("After", exact=True)).to_be_visible()
        panel().get_by_role("combobox").click()
        page.get_by_role("option").last.click()
        expect(panel().get_by_text("5. notes-4.txt · done")).to_be_visible()
        panel().get_by_role("link", name="View run").click()
        button("Compare results").click()
        expect(button("Queue remaining 3")).to_be_visible()
        page.reload()
        button("Compare results").click()
        button("Queue remaining 3").click()
        button("Confirm queue").click()
        expect(panel().get_by_text("Remaining files · done · 3 / 3")).to_be_visible(timeout=20000)
        expect(button("Queue remaining 3")).to_have_count(0)
        button("Close processing options").click()
        page.goto("/files")
        button("Processing options").click()
        panel().get_by_text("Keyword frequencies", exact=True).last.click()
        button("Review files").click()
        expect(panel().get_by_text("0 files selected")).to_be_visible()
        expect(button("Try 5 first")).to_have_count(0)
        assert len(list(Path(env["OSII_ROOT"]).glob("objects/*/enrichments/keywords--stats_keywords.json"))) == 8


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract executable required for OCR verification")
def test_processing_options_ocr_adds_variant(isolated_library):
    from osii.domain.artifacts.extraction_variants import list_extraction_variants

    root, source, env = isolated_library
    store = Path(env["OSII_ROOT"])
    pdf = source / "minutes.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((60, 100), "Winter birds in the forest", fontsize=24)
        doc.save(pdf)
    fid = NativeTextExtractor().extract(source_path=pdf, data_volume_root=source.parent, osii_store=store)["file_id"]
    primary = list_extraction_variants(store, fid)["primary_id"]
    notes = source / "text.txt"
    notes.write_text("Native text", encoding="utf-8")
    NativeTextExtractor().extract(source_path=notes, data_volume_root=source.parent, osii_store=store)
    service = DASHBOARD.parents[1] / "osii-core" / "services" / "local-tesseract"
    port = available_port()
    endpoint = f"http://127.0.0.1:{port}"
    env["OSII_PROCESSORS"] = endpoint
    command = [sys.executable, "-m", "uvicorn", "osii_local_tesseract.main:app", "--app-dir", str(service), "--port", str(port)]
    with (
        running_server(command, url=endpoint + "/health", cwd=root, env=env),
        running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env),
        dashboard_page(isolated_library, "processing-options-ocr") as page,
    ):
        page.goto("/files")
        page.get_by_role("button", name="Processing options").click()
        dialog = page.get_by_role("dialog", name="Processing options")
        dialog.get_by_text("Tesseract OCR — full page", exact=True).click()
        dialog.get_by_role("button", name="Review files").click()
        expect(dialog.get_by_text("Unsupported file type")).to_be_visible()
        dialog.get_by_role("button", name="Queue 1 file").click()
        dialog.get_by_role("button", name="Confirm queue").click()
        expect(dialog.get_by_text("Files · done · 1 / 1")).to_be_visible(timeout=30000)
        expect(dialog.get_by_text("Winter birds in the forest", exact=False)).to_have_count(2)
        variants = list_extraction_variants(store, fid)
        assert variants["primary_id"] == primary
        assert len(variants["variants"]) == 2


def test_processing_options_model_bridge(isolated_library):
    """Use the real bridge and a deterministic local stand-in for a chat provider."""
    root, source, env = isolated_library
    store = Path(env["OSII_ROOT"])
    for i in range(7):
        path = source / f"bird-{i}.txt"
        path.write_text(f"Report {i}. Woodpeckers forage in forests during winter.", encoding="utf-8")
        NativeTextExtractor().extract(source_path=path, data_volume_root=source.parent, osii_store=store)
    bridge_port, model_port = available_port(), available_port()
    bridge = f"http://127.0.0.1:{bridge_port}"
    provider = f"http://127.0.0.1:{model_port}"
    env.update(OSII_MODEL_BRIDGE_PORT=str(bridge_port), OSII_MODEL_GATEWAY_PUBLIC_URL=bridge + "/v1",
               OSII_PROCESSORS=bridge + "/file-topics," + bridge + "/file-summary")
    config = Path(env["OSII_CONFIG_DIR"])
    config.mkdir()
    (config / "models.toml").write_text(f"""
version = 1
[defaults]
chat = "first"
[models.first]
type = "openai-compatible"
base_url = "{provider}/v1"
model = "old"
capabilities = ["chat"]
[models.second]
type = "openai-compatible"
base_url = "{provider}/v1"
model = "new"
capabilities = ["chat"]
""")
    (root / "fixture_chat.py").write_text("""
from fastapi import FastAPI
import json
app = FastAPI()
@app.get("/health")
def health():
    return {"ok": True}
@app.post("/v1/chat/completions")
def chat(payload: dict):
    assert payload["model"] == "new"
    text = payload["messages"][-1]["content"]
    with open("received.txt", "a") as log:
        log.write(text.split(".")[0] + chr(10))
    topics = [{"topic": "Bird habitat", "evidence": "Woodpeckers forage in forests"}]
    return {"choices": [{"message": {"role": "assistant", "content": json.dumps({"topics": topics})}}]}
""")
    service = DASHBOARD.parents[1] / "osii-core" / "services" / "model-provider-bridge"
    with (
        running_server([sys.executable, "-m", "uvicorn", "fixture_chat:app", "--port", str(model_port)],
                       url=provider + "/health", cwd=root, env=env),
        running_server([sys.executable, "-m", "uvicorn", "osii_model_provider_bridge.main:app", "--app-dir", str(service),
                        "--port", str(bridge_port)], url=bridge + "/health", cwd=root, env=env),
        running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env),
        dashboard_page(isolated_library, "processing-options-model") as page,
    ):
        page.goto("/files")
        page.get_by_role("button", name="Processing options").click()
        dialog = page.get_by_role("dialog", name="Processing options")
        dialog.get_by_text("Add AI topics", exact=True).click()
        dialog.get_by_role("combobox", name="Language model").click()
        page.get_by_role("option", name="new · second").click()
        dialog.get_by_role("button", name="Review files").click()
        dialog.get_by_role("button", name="Try 5 first").click()
        assert not (root / "received.txt").exists()
        dialog.get_by_role("button", name="Queue 5 files").click()
        expect(dialog.get_by_text("Bird habitat — Woodpeckers forage in forests")).to_be_visible(timeout=12000)
        dialog.get_by_role("button", name="Queue remaining 2").click()
        dialog.get_by_role("button", name="Confirm queue").click()
        expect(dialog.get_by_text("Remaining files · done · 2 / 2")).to_be_visible(timeout=12000)
        assert sorted((root / "received.txt").read_text().splitlines()) == [f"Report {i}" for i in range(7)]
