"""Exercise the production dashboard against a temporary OSII-local library."""

from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

import pytest
import pymupdf
from playwright.sync_api import expect, sync_playwright

from osii.domain.artifacts.products import product_path, publish_product
from osii.domain.storage.objects import update_synthesis_provenance
from osii.extraction.native_text_extractor import NativeTextExtractor
from osii.indexing.chunking import write_chunk_manifest
from osii.search.lexical import build_bm25_index


DASHBOARD = Path(__file__).resolve().parents[1]
SAMPLE = DASHBOARD.parents[1] / "scripts" / "demo-data" / "nist-cloud-computing.pdf"


def available_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


@contextmanager
def running_process(command, *, cwd, env):
    with subprocess.Popen(command, cwd=cwd, env=env) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


@contextmanager
def running_server(command, *, url, cwd, env):
    with running_process(command, cwd=cwd, env=env) as process:
        deadline = time.monotonic() + 30
        while process.poll() is None and time.monotonic() < deadline:
            try:
                with urlopen(url, timeout=0.5) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError(f"Test server did not start at {url}: {command}")
        yield


@pytest.fixture
def isolated_library(tmp_path):
    root = tmp_path.resolve()
    source = root / "library" / "source"
    source.mkdir(parents=True)
    api_port = available_port()
    env = {
        **{key: value for key, value in os.environ.items()
           if not key.startswith(("OSII_", "OPENAI_", "OLLAMA_", "CHAT_", "EMBEDDING_", "DATABASE_URL"))},
        "OSII_STORAGE_BACKEND": "sidecar",
        "OSII_FILESYSTEM_MODE": "local",
        "OSII_ROOT": str(root / ".osii"),
        "OSII_CONFIG_DIR": str(root / "config"),
        "OSII_INVENTORY_DB": str(root / ".osii" / "state" / "inventory.sqlite3"),
        "SHARED_VOLUME_ROOT": str(source),
        "UPLOAD_ORIGINALS_ROOT": str(root / "uploads"),
        "OSII_API_PORT": str(api_port),
        "OSII_WORKER_POLL_SECONDS": "0.2",
        "CHAT_PROVIDER_CHAIN": "extractive",
    }
    return root, source, env


@contextmanager
def baseline_processors(library, extra_endpoints=()):
    root, _, env = library
    services = DASHBOARD.parents[1] / "osii-core" / "services"
    endpoints = list(extra_endpoints)
    with ExitStack() as stack:
        for name in ("local-extractor", "local-synthesizer", "local-enricher", "local-embedder"):
            port = available_port()
            endpoint = f"http://127.0.0.1:{port}"
            module = "osii_" + name.replace("-", "_")
            command = [sys.executable, "-m", "uvicorn", module + ".main:app", "--app-dir", str(services / name), "--port", str(port)]
            stack.enter_context(running_server(command, url=endpoint + "/health", cwd=root, env=env))
            endpoints.append(endpoint)
        env.update(OSII_PROCESSORS=",".join(endpoints), OSII_INTAKE_SYNTHESIZER="local.extractive-preview",
                   OSII_DEFAULT_EMBEDDER="local.hashing", EMBEDDING_MODEL="osii-local-hashing-v1")
        yield


@contextmanager
def dashboard_page(library, trace_name, *, folder_choices=(), file_choices=()):
    root, _, env = library
    api_port = env["OSII_API_PORT"]
    env = {**env, "OSII_TEST_FOLDER_CHOICES": json.dumps(folder_choices),
           "OSII_TEST_FILE_CHOICES": json.dumps(file_choices)}
    core = [sys.executable, "-m", "uvicorn", "browser_app:app", "--app-dir",
            str(DASHBOARD / "tests"), "--port", str(api_port)]
    with running_server(core, url=f"http://127.0.0.1:{api_port}/health", cwd=root, env=env):
        dashboard_port = available_port()
        base_url = f"http://127.0.0.1:{dashboard_port}"
        vite = DASHBOARD / "node_modules" / "vite" / "bin" / "vite.js"
        preview = ["node", str(vite), "preview", "--host", "127.0.0.1", "--port", str(dashboard_port), "--strictPort"]
        with running_server(preview, url=base_url, cwd=DASHBOARD, env=env), sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(base_url=base_url, viewport={"width": 1380, "height": 900})
            context.tracing.start(screenshots=True, snapshots=True)
            try:
                yield context.new_page()
            except Exception:
                context.tracing.stop(path=DASHBOARD / ".cache" / "browser" / f"{trace_name}.zip")
                raise
            finally:
                browser.close()


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Requires the native OCR program")
def test_ocr_search_opens_column_and_repeated_table_value(isolated_library):
    root, source, env = isolated_library
    sample = source / "reading-order.pdf"
    with pymupdf.open() as document, pymupdf.open() as scan:
        body = document.new_page(width=612, height=792)
        body.insert_text((145, 50), "Notes from the district office", fontsize=16)
        for i in range(10):
            body.insert_text((38, 95 + i * 16), "North staff visited the old mill.", fontsize=11)
            message = "West staff added a small pond." if i != 4 else "West staff tested the semaphore."
            body.insert_text((315, 95 + i * 16), message, fontsize=11)
        table = document.new_page(width=612, height=792)
        for i, label in enumerate(["Site", "Mill", "Forest", "Tower", "River", "Station"]):
            table.insert_text((50, 105 + i * 54), label, fontsize=11)
            table.insert_text((240, 105 + i * 54), "Status" if i == 0 else "OPEN", fontsize=11)
            table.insert_text((380, 105 + i * 54), "Count" if i == 0 else str(130 + i), fontsize=11)
        for x in (32, 222, 355, 572):
            table.draw_line((x, 85), (x, 409))
        for y in range(85, 410, 54):
            table.draw_line((32, y), (572, y))
        for page in document:
            original = scan.new_page(width=612, height=792)
            original.insert_image(original.rect, stream=page.get_pixmap(dpi=200).tobytes("png"))
            assert not original.get_text().strip()
        scan.save(sample)

    port = available_port()
    url = f"http://127.0.0.1:{port}"
    service = DASHBOARD.parents[1] / "osii-core" / "services" / "local-tesseract"
    command = [sys.executable, "-m", "uvicorn", "osii_local_tesseract.main:app", "--app-dir", str(service), "--port", str(port)]
    with (
        running_server(command, url=url + "/health", cwd=root, env=env),
        baseline_processors(isolated_library, [url]),
        running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env),
        dashboard_page(isolated_library, "ocr-search") as page,
    ):
        response = page.request.post("/api/runs", data={
            "queue_paths": [str(sample)], "processing_flow_id": "intermediate",
        })
        assert response.ok, response.text()
        run_id = response.json()["id"]
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            run = page.request.get(f"/api/runs/{run_id}").json()
            if run["status"] in ("done", "failed", "error"):
                break
            time.sleep(0.2)
        item, = run["items"]
        assert item["status"] == "done" and item["extractor"] == "local.tesseract-page-ocr", item
        assert run["indexing_status"] == "done", run["status"]
        file_id = item["file_id"]
        saved = page.request.get(f"/api/objects/{file_id}/extractions/canonical/texts").json()
        origins = [s["source_origin"] for s in saved["segments"] if s["kind"] == "text"]
        assert [o["reading_order"] for o in origins] == ["columns", "ruled_table"], saved["text"]
        assert "Tower\tOPEN" in saved["text"]

        page.goto(f"/files/{file_id}?page=2")
        expect(page.get_by_text("Page 2 of 2", exact=True)).to_be_visible()
        boxes = page.get_by_role("button", name="OCR boxes", exact=True)
        expect(boxes).to_have_attribute("aria-pressed", "false")
        expect(page.locator('[title^="OPEN"]')).to_have_count(0)
        boxes.click()
        expect(page.locator('[title^="OPEN"]').first).to_be_visible()
        expect(page.get_by_role("separator", name="Resize document panes")).to_have_count(0)

        page.goto("/search?q=semaphore&mode=lexical")
        page.get_by_text("Matched chunk", exact=False).first.click()
        expect(page.get_by_text("Page 1 of 2", exact=True)).to_be_visible()
        hit = page.locator('[data-ocr-hit="true"]')
        expect(hit).to_have_count(1)
        expect(hit).to_have_attribute("title", re.compile("semaphore", re.I))
        assert hit.evaluate("el => el.offsetLeft * 100 / el.offsetParent.clientWidth") > 50

        page.goto("/search?q=Tower%20OPEN&mode=lexical")
        page.get_by_text("Matched chunk", exact=False).first.click()
        expect(page.get_by_text("Page 2 of 2", exact=True)).to_be_visible()
        expect(hit).to_have_count(2)
        repeated = page.locator('[data-ocr-hit="true"][title^="OPEN"]')
        expect(repeated).to_have_count(1)
        assert 31 < repeated.evaluate("el => el.offsetTop * 100 / el.offsetParent.clientHeight") < 35
        page.get_by_role("button", name="Prev", exact=True).click()
        expect(page.get_by_text("Page 1 of 2", exact=True)).to_be_visible()

        page.goto("/admin/processors/local.tesseract-page-ocr")
        order = page.get_by_role("combobox", name=re.compile("Reading order", re.I))
        expect(order).to_have_text("auto")
        order.click()
        page.get_by_role("option", name="native", exact=True).click()
        page.get_by_role("button", name="Save settings", exact=True).click()
        expect(page.get_by_text("Processor settings saved.", exact=True)).to_be_visible()
        page.reload()
        expect(order).to_have_text("native")
        reopened = page.request.get(f"/api/objects/{file_id}/extractions/canonical/texts").json()
        assert reopened == saved


def test_scientific_markdown_renders_locally_without_source_html(isolated_library):
    _, source_dir, env = isolated_library
    source = source_dir / "equations.txt"
    source.write_text(
        "**Result** $x^2$\n\n<em>Literal markup</em>\n\n"
        r"\[\frac{1}{2}\]" "\n\n"
        "| Item | Count |\n|---|---|\n| Pages | 25 |\n\n"
        r"\begin{tabular}{cc} a & b \\ c & d \end{tabular}" "\n\n"
        "![remote](https://example.invalid/image.png)\n\n"
        "`$unrendered$`",
        encoding="utf-8",
    )
    extraction = NativeTextExtractor().extract(
        source_path=source, data_volume_root=source_dir.parent, osii_store=Path(env["OSII_ROOT"]),
    )
    with dashboard_page(isolated_library, "scientific-markdown") as page:
        page.goto(f"/files/{extraction['file_id']}")
        page.get_by_role("button", name="Split view", exact=True).click()
        rendered = page.locator(".mathpix-content")
        expect(rendered.locator("strong")).to_have_text("Result", timeout=15000)
        expect(rendered.locator("math msup")).to_be_visible()
        expect(rendered.locator("math mfrac")).to_be_visible()
        expect(rendered.locator("math mtable mtr")).to_have_count(2)
        expect(rendered.locator("table td").last).to_have_text("25")
        expect(rendered.locator("code")).to_have_text("$unrendered$")
        expect(rendered.locator("img")).to_have_count(0)
        expect(rendered.locator("em")).to_have_count(0)
        page.get_by_role("button", name="Render Markdown", exact=True).click()
        expect(rendered).to_have_count(0)
        expect(page.get_by_text("**Result** $x^2$", exact=False).last).to_be_visible()


def test_pdf_thumbnail_access_denied_and_retry(isolated_library):
    _, source_dir, env = isolated_library
    source = source_dir / SAMPLE.name
    shutil.copyfile(SAMPLE, source)
    extraction = NativeTextExtractor().extract(
        source_path=source, data_volume_root=source_dir.parent, osii_store=Path(env["OSII_ROOT"]),
    )
    original = f"**/api/objects/{extraction['file_id']}/source"
    with dashboard_page(isolated_library, "pdf-access-trace") as page:
        page.route(original, lambda route: route.fulfill(
            status=403, json={"error": "permission denied reading original file"},
        ))
        page.goto("/files")
        tile = page.get_by_role("button", name=f"Open file {SAMPLE.name}")
        expect(tile.get_by_role("img", name="Original PDF access denied")).to_be_visible()
        expect(tile.locator('[aria-label="Text thumbnail"]')).to_contain_text("Cloud Computing")
        tile.click()
        expect(page.get_by_role("alert")).to_contain_text("permission to read the folder")
        expect(page.get_by_role("alert")).to_contain_text(str(source.resolve()))

        page.unroute(original)
        page.get_by_role("button", name="Retry", exact=True).click()
        expect(page.get_by_text("Page 1 of 7", exact=True)).to_be_visible()
        page.goto("/files")
        expect(tile.get_by_role("img", name=f"{SAMPLE.name} thumbnail")).to_be_visible()
        expect(tile.get_by_role("img", name="Original PDF access denied")).to_have_count(0)


def test_pdf_preview_recovers_after_source_returns(isolated_library):
    root, source_dir, env = isolated_library
    source = source_dir / SAMPLE.name
    shutil.copyfile(SAMPLE, source)
    extraction = NativeTextExtractor().extract(
        source_path=source, data_volume_root=source_dir.parent, osii_store=Path(env["OSII_ROOT"]),
    )
    file_id = extraction["file_id"]
    disconnected = source.rename(root / "unmounted.pdf")

    with dashboard_page(isolated_library, "pdf-preview-trace") as page:
        page.goto(f"/files/{file_id}")
        expect(page.get_by_role("heading", name=SAMPLE.name)).to_be_visible()
        expect(page.get_by_role("heading", name="Original file", exact=True)).to_be_visible()
        breadcrumbs = page.get_by_role("navigation", name="Breadcrumbs")
        expect(breadcrumbs.get_by_role("link", name="Files")).to_have_attribute("href", "/files")
        expect(breadcrumbs.locator('[aria-current="page"]')).to_have_text(SAMPLE.name)
        expect(page.get_by_role("navigation", name="File products")).to_have_count(0)
        details = page.get_by_role("button", name="File details", exact=True)
        expect(details).to_have_attribute("aria-expanded", "false")
        page.get_by_role("button", name="Split view", exact=True).click()
        # Split view remounts the source. Wait for its own failed read before
        # restoring the file, or the new pane can load it without a retry.
        expect(page.get_by_role("separator", name="Resize document panes")).to_be_visible()
        expect(page.get_by_text("ubiquitous, convenient, on-demand network access", exact=False).first).to_be_visible()
        expect(page.get_by_role("alert")).to_contain_text("Original file unavailable")
        expect(page.get_by_role("alert")).to_contain_text(str(source.resolve()))

        disconnected.rename(source)
        page.get_by_role("button", name="Retry", exact=True).click()
        expect(page.get_by_text("Page 1 of 7", exact=True)).to_be_visible()
        page.wait_for_function(
            "document.querySelector('canvas')?.getContext('2d')?.getImageData(0, 0, 1, 1).data[3] === 255",
        )
        page.get_by_role("button", name="Next", exact=True).click()
        expect(page.get_by_text("Page 2 of 7", exact=True)).to_be_visible()
        details.click()
        expect(details).to_have_attribute("aria-expanded", "true")
        expect(page.get_by_role("separator", name="Resize document panes")).to_be_visible()
        expect(page.get_by_text("Page 2 of 7", exact=True)).to_be_visible()
        expect(page.get_by_role("main").get_by_role("link", name="Open OCR Workbench")).to_have_count(0)
        page.get_by_role("button", name="Single view", exact=True).click()
        expect(page.get_by_role("separator", name="Resize document panes")).to_have_count(0)
        expect(page.get_by_text(str(source.resolve()), exact=True)).to_be_visible()
        expect(page.get_by_text("File type", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Edit metadata")).to_be_enabled()
        page.get_by_role("button", name="Edit metadata").click()
        page.get_by_label("Descriptive title", exact=True).fill("Archived notes")
        page.get_by_role("button", name="Save metadata").click()
        expect(page.get_by_text("Edited metadata", exact=True)).to_be_visible()
        details.click()
        view = page.get_by_role("button", name="Choose document view")
        view.click()
        page.get_by_role("menuitem", name=re.compile("Collection membership")).click()
        expect(page.get_by_text("This file is part of no collections.", exact=True)).to_be_visible()
        view.click()
        page.get_by_role("menuitem", name="Original file", exact=True).click()
        page.get_by_role("button", name="Page 2 of 7", exact=True).click()
        page.get_by_role("textbox", name="Go to page").fill("4")
        page.get_by_role("textbox", name="Go to page").press("Enter")
        expect(page.get_by_text("Page 4 of 7", exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name="Original file", exact=True)).to_be_visible()
        expect(page.get_by_role("separator", name="Resize document panes")).to_have_count(0)
        page.goto(f"/files/{file_id}?report_source=S1&char_start=0&char_end=50")
        expect(page.get_by_role("heading", name="Cited passage", exact=True)).to_be_visible()
        expect(page.get_by_text("Cited passage · S1", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Cited passage", exact=True)).to_have_count(0)


def choose_intake(page, label):
    page.get_by_role("button", name="Choose files or folder", exact=True).click()
    page.get_by_role("menuitem", name=label, exact=True).click()


def queue_directory(page, path, names, status, *, last_folder=None):
    page.goto("/intake/advanced")
    flow = page.get_by_role("combobox", name="Processing flow")
    flow.click()
    page.get_by_role("option", name="Intermediate", exact=True).click()
    clear = page.get_by_role("button", name="Clear selection", exact=True)
    browse = page.get_by_role("button", name="Choose files or folder")
    browse.wait_for()
    if clear.count():
        clear.click()

    def opens(url, folder):
        parts = urlsplit(url)
        return parts.path == "/api/browse/page" and parse_qs(parts.query).get("path") == [str(folder)]

    held = []
    route_pattern = "**/api/browse/page?*"
    if last_folder:
        def delay_last_folder(route):
            if opens(route.request.url, last_folder):
                held.append(route)
            else:
                route.continue_()

        page.route(route_pattern, delay_last_folder)
        with page.expect_request(lambda request: opens(request.url, last_folder)):
            choose_intake(page, "Choose files")
    else:
        choose_intake(page, "Choose files")
    dialog = page.get_by_role("dialog", name="Select files")
    address = dialog.get_by_role("textbox", name="Folder path")
    address.fill(str(path))
    if last_folder:
        # Let the old request finish after the new path has been typed.
        previous, = held
        with page.expect_response(lambda response: opens(response.url, last_folder)):
            previous.continue_()
        page.unroute(route_pattern)
        expect(address).to_have_value(str(path))
    with page.expect_response(lambda response: opens(response.url, path)) as opened:
        dialog.get_by_role("button", name="Go", exact=True).click()
    assert opened.value.ok, opened.value.text()
    for name in names:
        dialog.get_by_text(name, exact=True).click()
    count = len(names)
    noun = "file" if count == 1 else "files"
    dialog.get_by_role("button", name=f"Use {count} {noun}").click()
    with page.expect_response(lambda response: response.url.endswith("/api/runs") and response.request.method == "POST") as queued:
        page.get_by_role("button", name=f"Queue {count} {noun}", exact=True).click()
    assert queued.value.ok, queued.value.text()
    run_id = queued.value.json()["id"]
    expect(page).to_have_url(re.compile(r"/queue$"))
    grid = page.get_by_role("table", name="Processing queue")
    row_status = "Failed" if status == "Completed with issues" else "Completed"
    rows = grid.get_by_role("row").filter(has=page.locator(f'a[href="/intake/runs/{run_id}"]'))
    expect(rows.get_by_text(row_status, exact=True).first).to_be_visible(timeout=30_000)
    page.wait_for_function("async id => (await (await fetch('/api/runs/' + id)).json()).status === 'done'", arg=run_id, polling=200)
    run_response = page.request.get("/api/runs/" + run_id)
    assert run_response.ok, run_response.text()
    run = run_response.json()
    assert run["indexing_status"] == "done", run.get("indexing_error")
    return run


def test_review_inferred_author_and_queue_metadata(isolated_library):
    _, source, env = isolated_library
    store = Path(env["OSII_ROOT"])
    document = source / "inspection.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((70, 90), "Inspection notes.")
        pdf.save(document)
    fid = NativeTextExtractor().extract(source_path=document, data_volume_root=source.parent, osii_store=store)["file_id"]
    update_synthesis_provenance(store, fid, synthesizer_name="ollama.synthesizer", synthesizer_version="test",
        config={"model": "local-first", "document_metadata": {
            "model": "alias", "title": {}, "author": {"value": "OSII"}, "date": {},
        }})
    with dashboard_page(isolated_library, "review-author") as page:
        def choices(route):
            response = route.fetch()
            route.fulfill(response=response, json={**response.json(), "models": [
                {"id": "first", "label": "Local first pass"}, {"id": "second", "label": "Review model"},
            ], "default_chat": "first"})

        def queue(route):
            payload = route.request.post_data_json
            assert payload["model"] == "second" and payload["field"] == "author"
            assert list(payload["selected"]) == [fid] and payload["selected"][fid]
            route.fulfill(json={"queued": [{"file_id": fid, "run_id": "review-run"}], "failed": []})

        page.route("**/api/scopes/metadata-review?*", choices)
        page.route("**/api/scopes/metadata-review/queue", queue)
        page.goto("/library-overview")
        panel = page.get_by_role("region", name="Document metadata", exact=True)
        expect(panel).to_contain_text("Includes AI-inferred values")
        expect(panel).not_to_contain_text("withheld")
        panel.get_by_role("button", name="OSII, 1 file, view sources").click()
        dialog = page.get_by_role("dialog", name="Sources for OSII")
        expect(dialog.get_by_role("link", name="source/inspection.pdf")).to_be_visible()
        expect(dialog).to_contain_text("Inferred · Ollama synthesis")
        expect(dialog).to_contain_text("local-first")
        expect(dialog).to_contain_text("No source quote saved.")
        expect(dialog.get_by_role("button", name="Queue metadata (0)")).to_be_disabled()
        dialog.get_by_role("checkbox", name="Select page").check()
        dialog.get_by_role("combobox", name="Rerun with").click()
        page.get_by_role("option", name="Review model").click()
        dialog.get_by_role("button", name="Queue metadata (1)").click()
        expect(dialog).to_contain_text("1 queued")
        expect(dialog.get_by_role("link", name="View run")).to_be_visible()



def test_flat_tree_defaults_and_collection_file_workspace(isolated_library):
    _, source, env = isolated_library
    store = Path(env["OSII_ROOT"])
    ids = []
    for filename in ["notes.txt", "agenda.md", "minutes.txt"]:
        document = source / filename
        document.write_text(f"Sample discussion of the next meeting in {filename}", encoding="utf-8")
        ids.append(NativeTextExtractor().extract(
            source_path=document, data_volume_root=source.parent, osii_store=store,
        )["file_id"])

    with dashboard_page(isolated_library, "collection-files") as page:
        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        page.goto("/files")
        expect(button("Open file notes.txt")).to_be_visible()
        expect(button("Thumbnail view")).to_have_attribute("aria-pressed", "true")
        button("Compact list").click()
        button("Tree").click()
        expect(button("Details view")).to_have_attribute("aria-pressed", "true")
        button("Thumbnail view").click()
        button("Flat").click()
        expect(button("Compact list")).to_have_attribute("aria-pressed", "true")
        button("Tree").click()
        expect(button("Thumbnail view")).to_have_attribute("aria-pressed", "true")
        page.goto("/browse")
        expect(button("Details view")).to_have_attribute("aria-pressed", "true")
        button("Flat").click()
        expect(button("Thumbnail view")).to_have_attribute("aria-pressed", "true")

        record = page.request.post("/api/collections", data={
            "name": "Team meetings", "description": "Notes and minutes. " * 15 + "Also includes agendas.",
        }).json()["collection"]
        url = f"/collections/{record['id']}"
        assert page.request.post("/api" + url + "/members", data={"file_ids": ids[:2]}).ok
        requests = []
        page.on("request", lambda request: requests.append(urlsplit(request.url).path))
        page.goto("/collections")
        expect(page.get_by_text("A collection groups files", exact=False)).to_be_visible()
        page.get_by_role("link", name=re.compile("Team meetings")).click()
        crumbs = page.get_by_role("navigation", name="Breadcrumbs")
        expect(crumbs.get_by_role("heading", name="Team meetings", level=1)).to_be_visible()
        expect(crumbs.get_by_text("Collection", exact=True)).to_be_visible()
        assert re.fullmatch(r"#[0-9a-fA-F]{6}", record["color"])
        rgb = bytes.fromhex(record["color"][1:])
        expect(crumbs.get_by_text("Collection", exact=True)).to_have_css("background-color", f"rgb({rgb[0]}, {rgb[1]}, {rgb[2]})")
        expect(crumbs.get_by_role("link", name="My library")).to_have_attribute("href", "/files")
        expect(button("Open file notes.txt")).to_be_visible()
        expect(page.get_by_text("2 files", exact=True)).to_be_visible()
        expect(page.get_by_text("No description", exact=True)).to_have_count(0)
        expect(button("Process collection")).to_have_count(0)
        assert "/api/scopes/overview" not in requests and "/api/processing-flows" not in requests
        assert button("Open file notes.txt").bounding_box()["y"] < 300
        button("Show more").click()
        expect(page.get_by_text("Also includes agendas.", exact=False)).to_be_visible()
        button("Show less").click()
        page.get_by_role("combobox", name="Sort files").click()
        page.get_by_role("option", name="Name (Z–A)").click()
        expect(page.get_by_role("button", name=re.compile("^Open file")).first).to_have_accessible_name("Open file notes.txt")
        button("List").click()
        button("Select files").click()
        page.get_by_role("checkbox", name="Select notes.txt").check()
        expect(page.get_by_role("button", name="Ask about this file")).to_be_visible()
        button("Cancel selection").click()
        button("Thumbnails").click()
        page.get_by_role("textbox", name="Filter files").fill("notes")
        expect(button("Open file agenda.md")).to_have_count(0)
        button("Open file notes.txt").click()
        crumbs.get_by_role("link", name="Team meetings").click()
        expect(page).to_have_url(re.compile(url + "$"))

        button("Collection actions").click()
        page.get_by_role("menuitem", name="Processing status").click()
        expect(crumbs.get_by_text("Processing status")).to_be_visible()
        expect(page.get_by_text("Text saved", exact=False)).to_contain_text("2 / 2")
        expect(button("Process collection")).to_be_enabled()
        expect(page.get_by_role("link", name="View queue")).to_have_attribute("href", "/queue")
        crumbs.get_by_role("link", name="Team meetings").click()
        for section in ["Collection overview", "Saved results"]:
            button("Collection actions").click()
            page.get_by_role("menuitem", name=section).click()
            expect(crumbs.get_by_text(section)).to_be_visible()
            crumbs.get_by_role("link", name="Team meetings").click()
        button("Add files").click()
        page.get_by_role("checkbox", name=re.compile("minutes.txt")).check()
        button("Add selected").click()
        expect(page.get_by_text("3 files", exact=True)).to_be_visible()
        button("Open file minutes.txt").hover()
        button("Remove minutes.txt from collection").click()
        button("Remove").click()
        expect(button("Open file minutes.txt")).to_have_count(0)
        expect(page.get_by_text("2 files", exact=True)).to_be_visible()
        assert (source / "minutes.txt").exists()
        button("Collection actions").click()
        page.get_by_role("menuitem", name="Inspect record").click()
        expect(page.get_by_role("region", name="Record details")).to_contain_text(record["color"])
        page.goto(url)
        expect(crumbs.get_by_text("Collection", exact=True)).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        expect(button("Collection actions")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_browse_custom_source_and_saved_folder_link(isolated_library):
    from osii.domain.storage.folders import write_folder_manifest
    from osii.domain.storage.root_descriptor import write_root_toml

    _, configured_root, env = isolated_library
    custom_root = configured_root.with_name("osii_files")
    nested = custom_root / "reports"
    nested.mkdir(parents=True)
    store = Path(env["OSII_ROOT"])
    for file, text in [
        (custom_root / "welcome.txt", "A document at the custom source root."),
        (nested / "inspection.txt", "A document in the reports folder."),
    ]:
        file.write_text(text, encoding="utf-8")
        NativeTextExtractor().extract(
            source_path=file, data_volume_root=custom_root.parent, osii_store=store,
        )
    write_root_toml(store, "root", container_path=str(custom_root))
    write_folder_manifest(store, "older-reports", "reports", [], [])

    # Reopening this saved library with a different configured source root
    # still needs to resolve legacy links against the recorded file paths.
    with dashboard_page(isolated_library, "browse-custom-source-trace") as page:
        page.goto("/")
        primary = page.get_by_role("navigation", name="Library views")
        expect(primary.get_by_text("Document Q&A", exact=True)).to_be_visible()
        primary.get_by_role("link", name=re.compile("^Files")).click()
        expect(page.get_by_role("button", name="Browse", exact=True)).to_have_count(0)
        expect(page.get_by_role("button", name="Document Q&A", exact=True)).to_be_visible()
        page.get_by_role("button", name="Tree", exact=True).click()
        expect(page.get_by_role("button", name="Tree", exact=True)).to_have_attribute("aria-pressed", "true")
        expect(page.get_by_role("button", name="Collapse osii_files")).to_be_visible()
        names = page.get_by_role("textbox", name="Filter this folder")
        names.fill("reports")
        expect(page.get_by_role("button", name="Open file welcome.txt")).to_have_count(0)
        expect(page.get_by_role("button", name="Open folder reports")).to_be_visible()
        names.fill("")
        expect(page.get_by_role("button", name="Open file welcome.txt")).to_be_visible()
        page.get_by_role("button", name="Expand reports", exact=True).click()
        expect(page.get_by_role("button", name="Open file inspection.txt")).to_be_visible()
        page.get_by_role("button", name="Compact list", exact=True).click()
        expect(page.get_by_role("columnheader", name="Modified")).to_have_count(0)
        page.get_by_role("button", name="Collapse reports", exact=True).click()
        page.get_by_role("button", name="Open folder osii_files", exact=True).click()
        expect(page.get_by_role("button", name="Open file welcome.txt", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Open file inspection.txt", exact=True)).to_have_count(0)
        page.get_by_role("button", name="Open folder reports", exact=True).click()
        expect(page.get_by_role("button", name="Open file inspection.txt", exact=True)).to_be_visible()

        page.get_by_role("button", name="Flat", exact=True).click()
        expect(page.get_by_role("button", name="Open file welcome.txt")).to_be_visible()
        page.get_by_role("button", name="Tree", exact=True).click()
        expect(page.get_by_role("button", name="Compact list")).to_have_attribute("aria-pressed", "true")
        page.get_by_role("button", name="Details view").click()
        expect(page.get_by_role("columnheader", name="Modified")).to_be_visible()
        page.get_by_role("button", name="Open file inspection.txt").click()
        page.get_by_role("navigation", name="Breadcrumbs").get_by_role("link", name="Files").click()
        expect(page.get_by_role("navigation", name="Folder path")).to_contain_text("reports")
        page.goto("/browse?folder_id=older-reports")
        expect(page.get_by_role("button", name="Open file inspection.txt", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Open file welcome.txt", exact=True)).to_have_count(0)


def test_browse_switches_saved_libraries_and_keeps_offline_files(isolated_library):
    root, first, env = isolated_library
    second = root / "offline reports"
    nested = second / "inspection"
    nested.mkdir(parents=True)
    online_doc = first / "local.txt"
    offline_doc = nested / "archived.txt"
    store = Path(env["OSII_ROOT"])
    for file in (online_doc, offline_doc):
        file.write_text(f"Saved text for {file.name}.", encoding="utf-8")
        NativeTextExtractor().extract(
            source_path=file, data_volume_root=first.parent, osii_store=store,
        )
    second.rename(root / "disconnected")

    with dashboard_page(isolated_library, "browse-libraries") as page:
        page.goto("/browse")
        picker = page.get_by_role("combobox", name="Saved folders")
        expect(picker).to_have_text("All folders")
        requests = []
        page.on("request", lambda request: requests.append(request.url)
                if "/api/browse/page" in request.url or request.url.endswith("/api/runs") and request.method == "POST"
                else None)
        page.get_by_role("button", name="Add shortcut", exact=True).click()
        add = page.get_by_role("dialog", name="Add shortcut")
        add.get_by_role("textbox", name="Folder path").fill(str(second))
        add.get_by_role("button", name="Add shortcut", exact=True).click()
        expect(picker).to_have_text(second.name)
        assert not requests
        page.get_by_role("button", name="Open folder inspection", exact=True).click()
        expect(page.get_by_role("button", name="Open file archived.txt", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Open file local.txt", exact=True)).to_have_count(0)
        expect(page.get_by_role("navigation", name="Folder path")).to_contain_text("offline reports")
        page.reload()
        expect(page.get_by_role("button", name="Open file archived.txt", exact=True)).to_be_visible()
        page.get_by_role("button", name="Shortcut options", exact=True).click()
        page.get_by_role("menuitem", name="Rename shortcut", exact=True).click()
        page.get_by_role("textbox", name="Shortcut name").fill("Archived inspections")
        page.get_by_role("button", name="Save name", exact=True).click()
        expect(picker).to_have_text("Archived inspections")

        picker.click()
        page.get_by_role("option", name=re.compile(r"^source\b")).click()
        expect(page.get_by_role("button", name="Open file local.txt", exact=True)).to_be_visible()
        picker.click()
        page.get_by_role("option", name=re.compile(r"^Archived inspections\b")).click()
        page.get_by_role("button", name="Shortcut options", exact=True).click()
        page.get_by_role("menuitem", name="Remove shortcut", exact=True).click()
        expect(picker).to_have_text("All folders")
        existing_path = "external/" + nested.as_posix().replace(":", "").lstrip("/")
        page.goto("/browse?" + urlencode({"path": existing_path}))
        expect(page.get_by_role("button", name="Open file archived.txt", exact=True)).to_be_visible()


def test_intake_from_two_locations_is_browsable_even_after_source_goes_offline(isolated_library):
    root, source, env = isolated_library
    first = source / "reports"
    second = source / "another-location" / "reports"
    first.mkdir()
    second.mkdir(parents=True)
    (first / "report.txt").write_text("The first source has inspection notes about thermal seals.")
    (second / "report.txt").write_text("The second source has inspection notes about copper joints.")
    (second / "damaged.pdf").write_bytes(b"%PDF-1.7\nThis is an intentionally invalid PDF fixture.\n")

    with (
        baseline_processors(isolated_library),
        running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env),
        dashboard_page(isolated_library, "intake-browse-trace") as page,
    ):
        first_run = queue_directory(page, first, ["report.txt"], "Completed")
        second_run = queue_directory(page, second, ["report.txt", "damaged.pdf"], "Completed with issues", last_folder=first)
        assert [item["status"] for item in first_run["items"]] == ["done"]
        assert sorted(item["status"] for item in second_run["items"]) == ["done", "error"]
        first_id, = first_run["indexing_file_ids"]
        second_id, = second_run["indexing_file_ids"]
        assert first_id != second_id

        detail_path = f"/intake/runs/{second_run['id']}"
        log_requests = []
        page.on("request", lambda request: log_requests.append(request.url)
                if request.url.endswith(f"/api/runs/{second_run['id']}/logs") else None)
        grid = page.get_by_role("table", name="Processing queue")
        expect(page.get_by_role("navigation", name="Main navigation").get_by_role("button", name="Queue", exact=True)).to_have_attribute("aria-current", "page")
        page.get_by_role("combobox", name="Disposition").click()
        page.get_by_role("option", name="Needs attention").click()
        expect(grid.get_by_role("link", name="report.txt")).to_have_count(0)
        grid.get_by_role("button", name="Extraction").click()
        expect(grid.get_by_role("columnheader", name="Extraction")).to_have_attribute("aria-sort", "ascending")
        failed_row = grid.get_by_role("row", name=re.compile("damaged.pdf"))
        expect(failed_row.locator(".MuiChip-colorError").get_by_text("Failed", exact=True).last).to_be_visible()
        failed_row.get_by_role("link", name="damaged.pdf").click()
        expect(page).to_have_url(re.compile(detail_path + "$"))
        breadcrumbs = page.get_by_role("navigation", name="Breadcrumbs")
        expect(breadcrumbs.get_by_role("link", name="Queue", exact=True)).to_have_attribute("href", "/queue")
        failures = page.get_by_role("region", name="Failures", exact=True)
        files = page.get_by_role("table", name="Files and processors")
        expect(failures).to_contain_text("damaged.pdf")
        expect(failures).to_contain_text("local.native-text")
        expect(files.get_by_role("row", name=re.compile("report.txt"))).to_contain_text("Read text · Completed · local.native-text")
        expect(files.get_by_role("row", name=re.compile("damaged.pdf"))).to_contain_text("Read text · Failed · local.tesseract-page-ocr")
        assert failures.evaluate("(node) => node.compareDocumentPosition(document.querySelector('table')) & Node.DOCUMENT_POSITION_FOLLOWING")
        expect(page.get_by_text("Refresh log", exact=True)).to_have_count(0)
        assert not log_requests

        page.context.grant_permissions(["clipboard-read", "clipboard-write"])
        page.get_by_role("button", name="Copy run report", exact=True).click()
        expect(page.get_by_role("status")).to_have_text("Run report copied.")
        report = json.loads(page.evaluate("navigator.clipboard.readText()"))
        assert report["run_id"] == second_run["id"]
        failed_item = next(item for item in report["items"] if item["status"] == "error")
        assert failed_item["diagnostics"][-1]["python"]["executable"]
        assert any("damaged.pdf" in line for line in report["logs"])
        assert not log_requests
        page.get_by_role("button", name="View diagnostics", exact=True).click()
        expect(page.get_by_role("textbox", name="Run report")).to_have_value(re.compile(r"python"))
        page.get_by_role("button", name="Hide diagnostics", exact=True).click()

        page.get_by_text("Run log", exact=True).click()
        expect(page.locator("details").filter(has_text="Run log")).to_contain_text("Extractor 'local.native-text' failed for damaged.pdf")
        assert not log_requests
        expect(page.get_by_role("button", name="Refresh log", exact=True)).to_be_visible()
        page.reload()
        expect(failures).to_be_visible()
        expect(page.get_by_role("button", name="Refresh log", exact=True)).to_have_count(0)
        breadcrumbs.get_by_role("link", name="Queue", exact=True).click()
        expect(page).to_have_url(re.compile(r"/queue$"))

        page.goto("/browse")
        expect(page.get_by_role("heading", name="Files", exact=True)).to_be_visible()
        page.get_by_role("button", name="Open folder source", exact=True).click()
        page.get_by_role("button", name="Open folder reports", exact=True).click()
        expect(page.get_by_role("table", name="Folder contents")).to_contain_text("report.txt")
        page.get_by_role("button", name="Folder details", exact=True).click()
        expect(page.get_by_role("complementary", name="Folder Details")).to_contain_text("source / reports")
        page.get_by_role("button", name="Close folder details").click()
        page.get_by_role("button", name="Open file report.txt").click()
        expect(page).to_have_url(re.compile("/files/" + first_id))

        second.parent.rename(root / "offline")
        page.goto("/browse")
        for name in second.relative_to(source.parent).parts:
            page.get_by_role("button", name="Open folder " + name, exact=True).click()
        expect(page.get_by_role("button", name="Open file damaged.pdf")).to_have_count(0)
        page.get_by_role("button", name="Open file report.txt").click()
        expect(page).to_have_url(re.compile("/files/" + second_id))
        expect(page.get_by_role("heading", name="Original file", exact=True)).to_be_visible()
        page.get_by_role("button", name="Choose document view").click()
        page.get_by_role("menuitem", name="local.native-text Primary", exact=True).click()
        expect(page.get_by_text("The second source has inspection notes about copper joints.", exact=False).first).to_be_visible()

        update_synthesis_provenance(root / ".osii", first_id, synthesizer_name="openai.synthesizer",
            synthesizer_version="test", config={"document_metadata": {
                "method": "text_llm", "title": {}, "author": {}, "date": {},
                "agency": {"value": "Test Inspection Office"}, "document_type": {"value": "report"},
            }})
        saved = page.request.put(f"/api/objects/{first_id}/metadata", data={"expected_revision": None, "values": {
            "author": "First File Editor", "agency": "Test Inspection Office", "document_type": "Report",
        }})
        assert saved.ok, saved.text()
        metadata = page.request.put(f"/api/objects/{second_id}/metadata", data={"expected_revision": None, "values": {
            "descriptive_title": "Copper joint inspections", "author": "Test Author", "agency": "Test Engineering Office",
            "document_type": "Report",
        }})
        assert metadata.ok, metadata.text()
        page.goto("/files")
        page.get_by_role("button", name="Display settings", exact=True).click()
        dialog = page.get_by_role("dialog", name="Display settings")
        dialog.get_by_role("combobox", name=re.compile("Tile label")).click()
        page.get_by_role("option", name="Descriptive title", exact=True).click()
        dialog.get_by_role("button", name="Save defaults").click()
        expect(page.get_by_role("button", name="Open file Copper joint inspections")).to_be_visible()
        expect(page.get_by_role("button", name="Open file report.txt", exact=True)).to_be_visible()

        folder = second.relative_to(source.parent).as_posix()
        page.goto("/browse?" + urlencode({"path": folder, "view": "icons"}))
        expect(page.get_by_role("button", name="Open file Copper joint inspections")).to_be_visible()

        page.goto("/library-overview")
        expect(page.get_by_role("region", name="File locations")).to_contain_text(str(second))
        overview = page.get_by_role("region", name="Document metadata", exact=True)
        expect(page.get_by_role("button", name="Reveal topics")).to_have_count(0)
        expect(overview).to_contain_text("Test Author")
        expect(overview.get_by_text("Includes AI-inferred values", exact=True)).to_have_count(0)
        overview.get_by_role("combobox", name=re.compile("Group by")).click()
        page.get_by_role("option", name="Agencies", exact=True).click()
        expect(overview).to_contain_text("Test Engineering Office")
        expect(overview).to_contain_text("Test Inspection Office")
        expect(overview.get_by_text("Includes AI-inferred values", exact=True)).to_have_count(1)
        expect(overview.get_by_text("OpenAI-compatible synthesis", exact=False)).to_have_count(0)
        overview.get_by_role("button", name="Test Inspection Office, 1 file, view sources").click()
        agency_sources = page.get_by_role("dialog", name="Sources for Test Inspection Office")
        expect(agency_sources.get_by_text("Inferred · OpenAI-compatible synthesis", exact=True)).to_be_visible()
        agency_sources.get_by_role("button", name="Close", exact=True).click()
        overview.get_by_role("combobox", name=re.compile("Group by")).click()
        page.get_by_role("option", name="Document types", exact=True).click()
        expect(overview.get_by_text("Report", exact=True)).to_have_count(1)
        overview.get_by_role("button", name="Report, 2 files, view sources").click()
        type_sources = page.get_by_role("dialog", name="Sources for Report")
        expect(type_sources.get_by_text("Edited", exact=True)).to_be_visible()
        expect(type_sources.get_by_text("Inferred · OpenAI-compatible synthesis", exact=True)).to_be_visible()
        expect(type_sources.get_by_text("1", exact=True)).to_have_count(2)
        type_sources.get_by_role("button", name="Close", exact=True).click()

        page.get_by_role("navigation", name="Main navigation").get_by_role("button", name="Toolbox", exact=True).click()
        expect(page).to_have_url(re.compile("/tools$"))
        expect(page.get_by_role("heading", name="Toolbox", exact=True)).to_be_visible()
        expect(page.get_by_text(re.compile(r"^(Reads|Writes)\b"))).to_have_count(0)

        (root / "offline").rename(second.parent)
        shutil.copyfile(SAMPLE, second / "damaged.pdf")
        page.goto("/queue")
        failed_row.get_by_role("button", name="Actions for damaged.pdf").click()
        actions = page.get_by_role("region", name="Actions for damaged.pdf")
        expect(actions.get_by_role("button", name="Summarize", exact=True)).to_be_disabled()
        actions.get_by_role("button", name="Retry reading in run").click()
        expect(page.get_by_role("alert").filter(has_text="Retry queued.")).to_be_visible()
        failed_row.get_by_role("link", name="damaged.pdf").click()
        expect(page.get_by_text("Completed", exact=True).first).to_be_visible(timeout=30_000)
        expect(failures).to_have_count(0, timeout=30_000)
        after_retry = page.request.get("/api/runs/" + second_run["id"]).json()
        good_item = next(item for item in second_run["items"] if item["status"] == "done")
        kept = next(item for item in after_retry["items"] if item["file_id"] == good_item["file_id"])
        assert kept["finished_at"] == good_item["finished_at"]
        assert kept["extraction_variant_id"] == good_item["extraction_variant_id"]


def test_simple_intake_reviews_only_the_open_library_and_reads_without_models(isolated_library):
    root, source, env = isolated_library
    nested = source / "Reports"
    nested.mkdir()
    (nested / "notes.txt").write_text("Observations about zirconium testing.")
    (source / "raw.bin").write_bytes(b"\x00\x01")
    settings = source / "osii-settings"
    settings.mkdir()
    (settings / "private.txt").write_text("Synthetic private application data.")
    env["OSII_CONFIG_DIR"] = str(settings)
    other = root / "elsewhere.txt"
    other.write_text("Unrelated notes")
    with (
        baseline_processors(isolated_library),
        running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env),
        dashboard_page(isolated_library, "library-intake", file_choices=[[str(other)]], folder_choices=[str(root)]) as page,
    ):
        requests = []
        page.on("request", lambda request: requests.append(urlsplit(request.url).path))
        page.goto("/intake")
        nav = page.get_by_role("navigation", name="Main navigation")
        expect(nav).to_contain_text(re.compile(r"Add & Process\s*Libraries\s*Intake & Setup\s*Services\s*Queue"))
        expect(page.get_by_role("heading", name="My library")).to_be_visible()
        expect(page.get_by_text(str(source), exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Simple", exact=True)).to_have_attribute("aria-pressed", "true")
        models = page.get_by_role("checkbox", name="Use models")
        expect(models).to_be_checked()
        models.uncheck()
        for choice in ("Choose files", "Choose subfolder"):
            choose_intake(page, choice)
            expect(page.get_by_role("alert").filter(has_text="inside the open library")).to_be_visible()
        assert "/api/resolve" not in requests
        assert not {"/api/admin/setup", "/api/processing-flows", "/api/admin/model-providers/discover",
                    "/api/queue/scan"}.intersection(requests)
        page.get_by_role("button", name="Review library files").click()
        process = page.get_by_role("button", name="Process 2 files", exact=True)
        expect(process).to_be_enabled()
        page.get_by_role("button", name="Advanced", exact=True).click()
        expect(page.get_by_role("button", name="Queue 2 files")).to_be_enabled()
        expect(models).not_to_be_checked()
        expect(page.get_by_role("combobox", name="Processing flow")).to_contain_text("Automatic")
        page.get_by_role("link", name="Check services").click()
        expect(page.get_by_role("heading", name="Services")).to_be_visible()
        page.get_by_role("link", name="Intake & Setup").click()
        expect(page).to_have_url(re.compile("/intake/advanced$"))
        page.get_by_role("button", name="Simple", exact=True).click()
        expect(page.get_by_role("link", name="Track progress in Queue")).to_have_attribute("href", "/queue")
        expect(process).to_be_enabled()
        assert requests.count("/api/resolve") == 1
        assert not any(path.startswith("/api/intake/quick-start/check/") for path in requests)
        expect(models).not_to_be_checked()
        (source / "later.txt").write_text("Added after review")
        with page.expect_response(lambda r: r.url.endswith("/api/runs") and r.request.method == "POST") as queued:
            process.click()
        assert queued.value.ok, queued.value.text()
        run_id = queued.value.json()["id"]
        expect(page.get_by_role("link", name="Browse saved files")).to_be_visible(timeout=30_000)
        run = page.request.get("/api/runs/" + run_id).json()
        assert run["selection"]["source_tree"] == str(source)
        assert run["model_targets"] == {} and not run["collection_id"]
        assert {Path(item["path"]).name: item["status"] for item in run["items"]} == {
            "notes.txt": "done", "raw.bin": "metadata_only",
        }
        results = page.request.post("/api/search", data={"mode": "lexical", "query": "zirconium"})
        assert results.ok and results.json()["results"]
        page.get_by_role("link", name="Browse saved files").click()
        expect(page.get_by_role("button", name="Open folder source", exact=True)).to_be_visible()
        nav.get_by_role("button", name="Intake & Setup", exact=True).click()
        page.get_by_role("button", name="Review library files").click()
        expect(page.get_by_role("button", name="Process 3 files")).to_be_enabled()


def test_large_library_review_can_narrow_to_a_subfolder_without_a_partial_run(isolated_library):
    _, source, _ = isolated_library
    small = source / "Samples"
    small.mkdir()
    (small / "one.txt").write_text("First sample")
    with (source / "oversized.bin").open("wb") as file:
        file.truncate(1024**3 + 1)
    with dashboard_page(isolated_library, "large-library", folder_choices=[str(small)]) as page:
        page.goto("/intake")
        page.get_by_role("button", name="Review library files").click()
        expect(page.get_by_role("alert").filter(has_text="Choose a smaller subfolder")).to_be_visible()
        expect(page.get_by_role("link", name="Open Queue", exact=True)).to_have_attribute("href", "/queue?stage=scan")
        expect(page.get_by_role("button", name="Process files", exact=True)).to_be_disabled()
        requests = []
        page.on("request", lambda request: requests.append(urlsplit(request.url).path))
        page.reload()
        expect(page.get_by_role("button", name="Review folder", exact=True)).to_be_visible()
        assert not {"/api/resolve", "/api/queue/scan"}.intersection(requests)
        page.get_by_role("checkbox", name="Use models").uncheck()
        choose_intake(page, "Choose subfolder")
        expect(page.get_by_role("button", name="Process 1 file")).to_be_enabled()
        expect(page.get_by_text(str(small), exact=True)).to_be_visible()
        expect(page.get_by_label("New collection name (optional)")).to_have_value("")
        assert page.request.get("/api/queue/activity").json()["queued"] == 0


def test_native_file_selection_queues_originals_from_multiple_folders(isolated_library):
    root, source, env = isolated_library
    other = source / "Other notes"
    other.mkdir()
    first = source / "Report, 1 & 2.txt"
    second = other / first.name
    removed = source / "Remove me.txt"
    missing = other / "Gone.txt"
    first.write_text("This report discusses alloy tests.")
    second.write_text("This second report discusses welding.")
    removed.write_text("This entry will be removed from the selection.")
    choices = [[str(first), str(removed)], [], [str(first), str(second), str(missing)]]
    with (
        baseline_processors(isolated_library),
        running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env),
        dashboard_page(isolated_library, "native-files", file_choices=choices) as page,
    ):
        requests = []
        page.on("request", lambda request: requests.append((request.method, urlsplit(request.url).path)))
        page.goto("/intake/advanced")
        page.get_by_role("combobox", name="Processing flow").click()
        page.get_by_role("option", name="Basic", exact=True).click()
        browse = page.get_by_role("button", name="Choose files or folder", exact=True)
        selected = page.get_by_role("list", name="Selected files")
        choose_intake(page, "Choose files")
        expect(selected.get_by_role("listitem")).to_have_count(2)
        expect(page.get_by_role("dialog")).to_have_count(0)
        choose_intake(page, "Add files")
        expect(browse).to_be_enabled()
        expect(selected.get_by_role("listitem")).to_have_count(2)
        choose_intake(page, "Add files")
        expect(selected.get_by_role("listitem")).to_have_count(3)
        expect(page.get_by_text("1 skipped", exact=True)).to_be_visible()
        expect(page.get_by_text(re.compile("Gone.txt"))).to_be_visible()
        selected.get_by_role("listitem").filter(has_text=removed.name).get_by_role("button", name="Remove").click()
        expect(selected.get_by_role("listitem")).to_have_count(2)
        page.reload()
        expect(selected).to_contain_text(str(first))
        expect(selected).to_contain_text(str(second))
        assert requests.count(("POST", "/api/browse/choose-files")) == 3
        assert ("POST", "/api/runs") not in requests
        assert ("POST", "/api/uploads") not in requests
        assert ("GET", "/api/browse/page") not in requests
        assert page.evaluate("localStorage.getItem('osii:last-folder')") == str(other)

        def reject_once(route):
            if route.request.method == "POST":
                route.fulfill(status=422, json={"detail": "Check the processing flow."})
            else:
                route.continue_()

        page.route("**/api/runs", reject_once)
        page.get_by_role("button", name="Queue 2 files", exact=True).click()
        expect(page.get_by_text("Check the processing flow.")).to_be_visible()
        expect(selected.get_by_role("listitem")).to_have_count(2)
        page.unroute("**/api/runs", reject_once)
        with page.expect_response(lambda r: r.url.endswith("/api/runs") and r.request.method == "POST") as queued:
            page.get_by_role("button", name="Queue 2 files", exact=True).click()
        assert queued.value.ok, queued.value.text()
        run_id = queued.value.json()["id"]
        grid = page.get_by_role("table", name="Processing queue")
        expect(grid.get_by_text("Completed", exact=True)).to_have_count(2, timeout=30_000)
        result = page.request.get(f"/api/runs/{run_id}").json()
        assert set(result["selection"]["paths"]) == {str(first), str(second)}
        assert [item["status"] for item in result["items"]] == ["done", "done"]
        assert not any(Path(env["UPLOAD_ORIGINALS_ROOT"]).iterdir())
        page.goto("/intake/advanced")
        expect(browse).to_be_visible()
        expect(selected).to_have_count(0)


def test_native_folder_selection_in_libraries_intake_and_shortcuts(isolated_library):
    _, source, _ = isolated_library
    folder = source / "Notes & café"
    folder.mkdir()
    (folder / "one.txt").write_text("One file.")
    answers = [str(folder), None, str(folder), None, str(folder)]
    with dashboard_page(isolated_library, "native-folder", folder_choices=answers) as page:
        requests = []
        page.on("request", lambda request: requests.append(urlsplit(request.url).path))

        page.goto("/libraries")
        page.get_by_role("button", name="Add library", exact=True).click()
        dialog = page.get_by_role("dialog", name="Add library")
        expect(dialog.get_by_label("Document folder")).to_have_value("")
        assert "/api/browse/choose-folder" not in requests
        browse = dialog.get_by_role("button", name="Browse…")
        browse.click()
        expect(dialog.get_by_label("Document folder")).to_have_value(str(folder))
        expect(dialog.get_by_label("Library name")).to_have_value(folder.name)
        dialog.get_by_label("Library name").fill("Keep this name")
        browse.click()
        expect(browse).to_be_enabled()
        expect(dialog.get_by_label("Document folder")).to_have_value(str(folder))
        expect(dialog.get_by_label("Library name")).to_have_value("Keep this name")
        assert "/api/resolve" not in requests
        dialog.get_by_role("button", name="Cancel").click()

        page.goto("/intake/advanced")
        add = page.get_by_role("button", name="Choose files or folder", exact=True)
        choose_intake(page, "Choose subfolder")
        name = page.get_by_label("New collection name (optional)")
        expect(name).to_have_value("")
        name.fill("Existing selection")
        choose_intake(page, "Choose subfolder")
        expect(add).to_be_enabled()
        expect(name).to_have_value("Existing selection")
        expect(page.get_by_role("dialog")).to_have_count(0)

        page.goto("/browse")
        page.get_by_role("button", name="Add shortcut", exact=True).click()
        shortcut = page.get_by_role("dialog", name="Add shortcut")
        shortcut.get_by_role("button", name="Browse…").click()
        expect(shortcut.get_by_label("Folder path")).to_have_value(str(folder))
        assert requests.count("/api/browse/choose-folder") == 5
        assert "/api/browse/page" not in requests
        assert "/api/browse/roots" not in requests


def test_intake_folder_tree_while_configured_share_is_offline(isolated_library):
    root, source, env = isolated_library
    source.rmdir()
    library = root / "Archive"
    local = library / "Local notes"
    nested = local / "Projects" / "2026"
    nested.mkdir(parents=True)
    (local / "overview.txt").write_text("A local overview of the research program.")
    (nested / "findings.txt").write_text("The results describe reliable alloy testing.")

    with (
        baseline_processors(isolated_library),
        running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env),
        dashboard_page(isolated_library, "offline-folder-tree") as page,
    ):
        page.goto("/intake/advanced")
        page.get_by_role("button", name="Review library files").click()
        expect(page.get_by_role("alert").filter(has_text="Folder or file not found")).to_be_visible()
        page.get_by_role("link", name="Change library").click()
        page.get_by_role("button", name="Add library").click()
        add = page.get_by_role("dialog", name="Add library")
        add.get_by_label("Document folder").fill(str(library))
        add.get_by_role("button", name="Add and open").click()
        expect(page).to_have_url(re.compile("/intake/advanced$"))
        choose_intake(page, "Choose subfolder")
        dialog = page.get_by_role("dialog", name="Choose subfolder")
        expect(dialog.get_by_role("textbox", name="Folder path")).to_have_value(str(library))
        dialog.get_by_role("textbox", name="Folder path").fill(str(local))
        dialog.get_by_role("button", name="Go", exact=True).click()
        dialog.get_by_role("button", name="Use folder and subfolders").click()
        page.get_by_role("textbox", name="New collection name (optional)").fill(local.name)

        page.get_by_role("combobox", name="Processing flow").click()
        page.get_by_role("option", name="Basic", exact=True).click()
        # Keep the selected tree across a reload, and queue only the reviewed paths.
        page.reload()
        page.get_by_role("button", name="Review folder", exact=True).click()
        queue = page.get_by_role("button", name="Queue 2 files", exact=True)
        queue.wait_for()
        (nested / "added-after-review.txt").write_text("This file was added after the selection.")
        with page.expect_response(lambda response: response.url.endswith("/api/runs") and response.request.method == "POST") as queued:
            queue.click()
        assert queued.value.ok, queued.value.text()
        run_id = queued.value.json()["id"]
        grid = page.get_by_role("table", name="Processing queue")
        findings_row = grid.get_by_role("row", name=re.compile("findings.txt"))
        expect(findings_row.get_by_text("Completed", exact=True)).to_be_visible(timeout=30_000)
        result = page.request.get(f"/api/runs/{run_id}").json()
        assert result["selection"]["source_tree"] == str(local)
        assert set(result["selection"]["paths"]) == {str(local / "overview.txt"), str(nested / "findings.txt")}
        assert result["indexing_status"] == "done"
        members = page.request.get(f"/api/collections/{result['collection_id']}/members").json()
        assert set(members["file_ids"]) == set(result["indexing_file_ids"])
        assert members["collection"]["name"] == local.name
        findings = next(item["file_id"] for item in result["items"] if item["path"] == str(nested / "findings.txt"))
        original = page.request.get(f"/api/objects/{findings}/source")
        assert original.ok, original.text()
        assert "reliable alloy testing" in original.text()
        folder_path = nested.relative_to(library.parent).as_posix()
        browse = page.request.get("/api/catalog/browse", params={"path": folder_path}).json()
        assert [item["name"] for item in browse["items"]] == ["findings.txt"]
        page.get_by_role("combobox", name=re.compile(r"^Scope")).click()
        page.get_by_role("option", name="Collections", exact=True).click()
        expect(findings_row).to_have_count(0)
        rollup = grid.get_by_role("row").filter(has=page.get_by_role("link", name="Local notes", exact=True))
        expect(rollup.get_by_text("Completed", exact=True)).to_be_visible()
        page.get_by_role("combobox", name=re.compile(r"^Scope")).click()
        page.get_by_role("option", name="Files", exact=True).click()
        findings_row.get_by_role("checkbox", name="Select findings.txt").check()
        page.get_by_role("button", name="Requeue 1 file").click()
        dialog = page.get_by_role("dialog", name="Requeue 1 file")
        with page.expect_response(lambda response: response.url.endswith("/api/runs") and response.request.method == "POST") as repeated:
            dialog.get_by_role("button", name="Queue files").click()
        assert repeated.value.ok, repeated.value.text()
        requeued = repeated.value.json()
        assert requeued["id"] != run_id and requeued["resolved_count"] == 1
        saved = page.request.get(f"/api/runs/{requeued['id']}").json()
        assert saved["selection"]["paths"] == [str(nested / "findings.txt")]


def test_shared_source_picker_and_one_off_questions(isolated_library):
    from osii.domain.storage.folders import write_folder_manifest
    from osii.domain.storage.root_descriptor import write_root_toml

    root, source, env = isolated_library
    store = Path(env["OSII_ROOT"])
    for folder, name in [("Issues", "report.txt"), ("Issues", "index.txt"), ("Copies", "report.txt")]:
        path = source / folder / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(f"Document from {folder} in {name}.")
        NativeTextExtractor().extract(source_path=path, data_volume_root=source.parent, osii_store=store)
    write_root_toml(store, "root", container_path=str(source))
    write_folder_manifest(store, "issues", "Issues", [], [])
    write_folder_manifest(store, "copies", "Copies", [], [])

    with dashboard_page(isolated_library, "question-sources") as page:
        records = page.request.get("/api/scopes/sources?kind=object").json()["items"]
        assert len(records) == 3
        ids = {item["path"].split("/", 1)[1]: item["id"] for item in records}
        first = ids["Issues/report.txt"]
        page.goto("/files/" + first)
        expect(page.get_by_role("link", name="Ask about this file")).to_be_visible()
        for path in ["/files", "/browse"]:
            page.goto(path)
            if path == "/browse":
                page.get_by_role("textbox", name="Filter this folder").fill("index")
            recent = page.get_by_role("button", name="Recent files", exact=True)
            expect(recent).to_have_text("Recent files")
            recent.click()
            history = page.get_by_role("dialog", name="Recent files")
            expect(history.get_by_role("textbox", name="Find recent files")).to_be_visible()
            history.get_by_role("button").filter(has_text="Issues/report.txt").click()
            expect(page).to_have_url(re.compile("/files/" + first))
            page.go_back()
            if path == "/browse":
                expect(page.get_by_role("textbox", name="Filter this folder")).to_have_value("index")
        page.goto("/files/" + first)
        page.get_by_role("link", name="Ask about this file").click()
        source_button = page.get_by_role("button", name=re.compile("^Ask about ·"))
        expect(source_button).to_contain_text("Issues/report.txt")
        table = page.get_by_role("table", name="Recently modified")
        expect(table.get_by_role("link", name="report.txt")).to_have_attribute("href", "/files/" + first)
        expect(table).not_to_contain_text("index.txt")
        source_button.click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_role("button", name="Add another file").click()
        dialog.get_by_role("textbox", name="Find sources").fill("Copies/report")
        dialog.get_by_role("button").filter(has_text="Copies/report.txt").click()
        dialog.get_by_role("button", name="Use 2 files").click()
        expect(source_button).to_contain_text("2 files")
        expect(table.get_by_role("link", name="report.txt")).to_have_count(2)
        assert "selection=" in page.url and first not in page.url
        page.reload()
        expect(source_button).to_contain_text("2 files")
        source_button.click()
        dialog.get_by_role("button", name="Add more files").click()
        dialog.get_by_role("button", name="Browse folders").click()
        dialog.get_by_role("button").filter(has_text="Issues").click()
        dialog.get_by_role("button").filter(has_text="index.txt").click()
        dialog.get_by_role("button", name="Review selected files").click()
        expect(dialog.get_by_role("button", name="Use 3 files")).to_be_enabled()
        dialog.get_by_role("button").filter(has_text="index.txt").click()
        expect(dialog.get_by_role("button", name="Use 2 files")).to_be_enabled()
        dialog.get_by_role("button", name="Other sources").click()
        expect(dialog.get_by_role("button", name=re.compile("Selected files.*2 files"))).to_be_visible()
        dialog.get_by_role("button", name="Folders", exact=True).click()
        dialog.get_by_role("button", name="Browse Issues").click()
        expect(dialog.get_by_role("button").filter(has_text="index.txt")).to_be_visible()
        dialog.get_by_role("button", name="Use this folder").click()
        expect(source_button).to_contain_text("Issues")
        expect(table).to_contain_text("index.txt")
        expect(table.get_by_role("link", name="report.txt")).to_have_count(1)
        assert page.request.get("/api/scopes/collections").json()["scopes"] == []

        page.goto("/browse?path=source%2FIssues")
        page.get_by_role("button", name="Ask about this folder").click()
        expect(page).to_have_url(re.compile("folder=issues"))
        page.goto("/files?view=list")
        page.get_by_role("button", name="Select files", exact=True).click()
        page.get_by_role("checkbox", name="Select report.txt").first.check()
        page.get_by_role("checkbox", name="Select index.txt").check()
        page.get_by_role("button", name="Ask about 2 files").click()
        expect(source_button).to_contain_text("2 files")
        page.goto("/search")
        page.get_by_role("button", name=re.compile("^Search in ·")).click()
        dialog.get_by_role("textbox", name="Find sources").fill("index.txt")
        dialog.get_by_role("button").filter(has_text="index.txt").click()
        search_source = page.get_by_role("button", name=re.compile("^Search in ·"))
        expect(search_source).to_contain_text("index.txt")
        expect(page.get_by_role("link", name="Ask about this source")).to_have_count(0)
        page.set_viewport_size({"width": 390, "height": 820})
        search_source.click()
        dialog.get_by_role("button", name="Files", exact=True).click()
        expect(dialog.get_by_role("button").filter(has_text="Issues/report.txt")).to_be_visible()
        assert dialog.evaluate("node => node.scrollWidth <= node.clientWidth")
        assert page.request.get("/api/scopes/collections").json()["scopes"] == []


def test_qa_comprehensive_review_consent_and_coverage(isolated_library):
    with dashboard_page(isolated_library, "qa-comprehensive") as page:
        run_id = "c" * 32
        model = dict(alias="demo", model="reader", host="example.invalid", name="Remote",
                     fingerprint="test", remote=True)
        calls = []
        question = "Why did the trail move?"
        offer = dict(study={"kind": "question"}, documents=343, missing=0, characters=10351737,
                     sections=822, combine_calls=165, membership="f" * 64)
        item = dict(ref="S1", quote="wet soil", observation="Drainage concern", char_start=1, char_end=9, page=2)
        doc = dict(file_id="doc", filename="Spring issue.pdf", full_chars=50, checked=50, findings=[item],
                   sections=1, completed=1, outcome="found")
        review = dict(model="reader", examined=343, found=1, none=342, missing=0, pending=0, failed=0,
                      answer="Drainage concerns [S1]", documents=[doc], matched=343, limit=20,
                      citations=[dict(item, filename=doc["filename"], file_id="doc")])
        job = dict(run_id=run_id, question=question, status="paused",
                   review={**review, "answer": None, "examined": 1, "pending": 342, "none": 0},
                   coverage=dict(documents=343, completed_documents=1, processed_characters=50,
                                 completed_batches=1, map_batches=822, documents_without_text=0))

        def preview(route):
            calls.append(route.request.post_data_json)
            route.fulfill(json=dict(answer="Review this analysis.", model="reader", panels=[
                dict(step=dict(action="analysis", title="Comprehensive analysis"), rows=[], offer=offer)
            ]))

        def submit(route):
            calls.append(route.request.post_data_json)
            route.fulfill(status=202, json={"run_id": run_id})

        def resume(route):
            job.update(status="done", review=review)
            job["coverage"].update(completed_documents=343, completed_batches=822, processed_characters=10351737)
            route.fulfill(json={"run_id": run_id, "status": "queued", "queue_status": "queued"})

        def report(route):
            params = parse_qs(urlsplit(route.request.url).query)
            if params.get("outcome") == ["none"]:
                other = dict(doc, filename="Winter issue.pdf", findings=[], outcome="none")
                route.fulfill(json={**job, "review": {**review, "documents": [other], "matched": 342}})
            else:
                route.fulfill(json=job)

        page.route("**/api/document-qa/models", lambda r: r.fulfill(json={"models": [model]}))
        page.route("**/api/document-qa", preview)
        page.route("**/api/document-qa/analysis", submit)
        page.route("**/api/document-qa/analysis/" + run_id + "*", report)
        page.route("**/api/runs/" + run_id + "/resume", resume)
        page.route("**/api/document-qa/analysis/" + run_id + "/coverage.csv*",
                   lambda r: r.fulfill(content_type="text/csv", body="Filename,Outcome\nSpring issue.pdf,found"))
        page.goto("/tools/ask?library=all")
        page.get_by_role("button", name="Examine every file").click()
        page.get_by_role("textbox", name="Ask a question").fill(question)
        page.get_by_role("button", name="Preview analysis").click()
        expect(page.get_by_text("343 of 343 files ready")).to_be_visible()
        assert len(calls) == 1 and calls[0]["comprehensive"] and not calls[0]["confirmed"]
        start = page.get_by_role("button", name="Start analysis in Queue")
        expect(start).to_be_disabled()
        page.get_by_role("checkbox", name=re.compile("full saved text")).check()
        start.click()
        expect(page.get_by_text("1 of 343 files examined")).to_be_visible()
        assert len(calls) == 2 and calls[1]["approved"] and calls[1]["confirmed"]
        page.get_by_role("button", name="Resume", exact=True).click()
        expect(page.get_by_text("343 of 343 files examined")).to_be_visible()
        page.get_by_role("button", name="[S1]").click()
        expect(page.get_by_role("link", name=re.compile(r"^\[S1\]")).first).to_have_attribute(
            "href", "/files/doc?char_start=1&char_end=9&page=2")
        page.get_by_role("button", name="No findings · 342").click()
        expect(page.get_by_text("Winter issue.pdf")).to_be_visible()
        with page.expect_download() as download:
            page.get_by_role("button", name="Download coverage CSV").click()
        assert "Spring issue.pdf" in download.value.path().read_text(encoding="utf-8-sig")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_qa_queued_worker_and_error_diagnostics(isolated_library):
    """Check the state a user sees after reopening a long-running analysis."""
    with dashboard_page(isolated_library, "qa-progress") as page:
        run_id, other_id = "a" * 32, "b" * 32
        job = dict(run_id=run_id, question="How have themes changed?", status="queued",
                   coverage=dict(documents=12, completed_documents=0, processed_characters=0,
                                 completed_batches=0, map_batches=5, documents_without_text=0))
        activity = dict(queued=1, running=1, paused=0, worker_available=True, runs=[
            dict(run_id=other_id, title="Standard intake", status="running", completed=17, total=40,
                 stage="Generate summary", file="example.pdf", embedding=False)
        ])
        page.route("**/api/queue/activity", lambda route: route.fulfill(json=activity))
        page.route("**/api/runs/" + run_id, lambda route: route.fulfill(
            json=dict(id=run_id, created_at="2025-01-01T00:00:00Z", status="queued")))
        endpoint = "**/api/document-qa/analysis/" + run_id + "*"
        page.route(endpoint, lambda route: route.fulfill(json=job))
        page.goto("/tools/ask?library=all&analysis=" + run_id)
        expect(page.get_by_text("Queued · worker busy")).to_be_visible()
        expect(page.get_by_text("12 documents selected")).to_be_visible()
        expect(page.get_by_text(re.compile("Submitted .* ago"))).to_be_visible()
        expect(page.get_by_role("link", name="Standard intake")).to_have_attribute("href", "/intake/runs/" + other_id)
        expect(page.get_by_text(re.compile("17/40 complete.*Generate summary"))).to_be_visible()
        expect(page.get_by_role("progressbar")).to_have_count(0)

        activity.update(worker_available=False)
        page.reload()
        expect(page.get_by_text("Worker unavailable", exact=True)).to_be_visible()
        expect(page.get_by_text("Queued · worker busy")).to_have_count(0)

        activity.update(worker_available=True, queued=0, runs=[])
        job.update(status="running")
        job["coverage"].update(completed_batches=2, completed_documents=4)
        page.reload()
        expect(page.get_by_role("progressbar", name="Text batches")).to_have_attribute("aria-valuenow", "40")
        job.update(status="error", progress=dict(phase="Checking evidence", completed=3, total=8),
                   error="Chat request failed (HTTP 429). Bearer private-example")
        expect(page.get_by_text(re.compile("Analysis failed.*Checking evidence.*3/8"))).to_be_visible(timeout=10000)
        expect(page.get_by_text(re.compile("endpoint is rate limited"))).to_be_visible()
        expect(page.get_by_text("private-example", exact=False)).to_have_count(0)
        expect(page.get_by_role("button", name="Copy details")).to_be_visible()

        page.route(endpoint, lambda route: route.fulfill(status=503, json=dict(detail="Service unavailable")))
        page.reload()
        expect(page.get_by_text("Could not refresh analysis")).to_be_visible()
        page.unroute(endpoint)
        page.route(endpoint, lambda route: route.fulfill(json={**job, "status": "paused", "error": None}))
        page.get_by_role("button", name="Check again").click()
        expect(page.get_by_role("link", name="Open run to resume")).to_have_attribute("href", "/intake/runs/" + run_id)


def test_qa_question_and_submission_errors_do_not_resubmit(isolated_library):
    with dashboard_page(isolated_library, "qa-errors") as page:
        calls = []
        model = dict(alias="demo", model="test-model", host="localhost", name="Local",
                     fingerprint="test", remote=False)
        page.route("**/api/document-qa/models", lambda route: route.fulfill(json={"models": [model]}))
        page.route("**/api/queue/activity", lambda route: route.fulfill(
            json=dict(queued=0, running=1, paused=0, worker_available=True, runs=[])))

        def ask(route):
            calls.append(route.request.method)
            if len(calls) == 1:
                route.fulfill(status=502, json={"detail": "Chat request failed (HTTP 401)."})
                return
            offer = dict(study=dict(kind="themes", subjects=[]), documents=6, membership="f" * 64)
            route.fulfill(json=dict(answer="Review this analysis.", model=model["model"], panels=[
                dict(step=dict(action="analysis", title="Compare themes"), rows=[], offer=offer)
            ]))

        def submit(route):
            calls.append("submit")
            route.fulfill(status=503, json={"detail": "Connection interrupted"})

        page.route("**/api/document-qa", ask)
        page.route("**/api/document-qa/analysis", submit)
        page.goto("/tools/ask?library=all")
        prompt = page.get_by_role("textbox", name="Ask a question")
        prompt.fill("What changed?")
        prompt.press("Enter")
        expect(page.get_by_text("Question failed")).to_be_visible()
        expect(page.get_by_text(re.compile("Check the API key"))).to_be_visible()
        expect(prompt).to_have_value("What changed?")
        prompt.press("Enter")
        expect(page.get_by_text(re.compile("Analysis may have to wait"))).to_be_visible()
        page.get_by_role("button", name="Run analysis").click()
        expect(page.get_by_text("Could not confirm submission")).to_be_visible()
        expect(page.get_by_text("Check Queue before submitting again.")).to_be_visible()
        assert calls == ["POST", "POST", "submit"]


def test_scan_only_library_browse_analyze_and_promote_files(isolated_library):
    root, source, env = isolated_library
    folder = source / "Projects"
    folder.mkdir()
    (folder / "reports.txt").write_text("The community agreed to restore the historic bridge in April.")
    (source / "example.zip").write_bytes(b"archive")
    (source / "Thumbs.db").touch()
    (folder / "favicon.ico").touch()
    (folder / "notes.txt").write_text("The annual picnic is in May.")
    with baseline_processors(isolated_library), running_process(
        [sys.executable, "-m", "osii.worker"], cwd=root, env=env
    ), dashboard_page(isolated_library, "scan-library") as page:
        key = page.request.post("/api/queue/scan", data={}).json()["run_id"]
        page.goto("/intake/runs/" + key)
        expect(page.get_by_text("Completed", exact=True)).to_be_visible(timeout=15000)
        page.goto(f"/tools/data?view=sql&scan={key}")
        editor = page.get_by_role("textbox", name="SELECT query")
        expect(editor).to_have_value(re.compile("FROM .files."))
        editor.fill("SELECT name FROM files WHERE name = 'reports.txt'")
        page.get_by_role("button", name="Run SELECT").click()
        expect(page.get_by_role("table", name="Query results")).to_contain_text("reports.txt")
        for path in ("/browse", "/library-overview"):
            page.goto(path)
            grid = page.get_by_role("table", name="Scanned files")
            expect(grid).to_contain_text("reports.txt")
            expect(grid).not_to_contain_text("favicon.ico")
            expect(grid).not_to_contain_text("Thumbs.db")
            if path == "/browse":
                expect(page.get_by_role("button", name="Processed files · 0")).to_be_visible()
            else:
                picker = page.get_by_role("button", name=re.compile("^Source ·"))
                expect(picker).to_contain_text("Scan")
                picker.click()
                dialog = page.get_by_role("dialog", name="Choose a source")
                expect(dialog.get_by_role("button", name="Entire library")).to_be_visible()
                dialog.get_by_role("button", name="Close source picker").click()
            page.get_by_role("textbox", name="Find files or folders").fill("PROJECTS")
            expect(grid).not_to_contain_text("example.zip")
            grid.get_by_role("checkbox", name="Select Projects/reports.txt").check()
            page.get_by_role("textbox", name="Find files or folders").fill("zip")
            expect(grid).not_to_contain_text("notes.txt")
            expect(grid).to_contain_text("example.zip")
            expect(page.get_by_role("button", name=re.compile("Review & queue 1"))).to_be_visible()
        grid.get_by_role("checkbox", name="Select example.zip").check()
        page.get_by_role("button", name=re.compile("Review & queue 2")).click()
        dialog = page.get_by_role("dialog", name="Review 2 files")
        expect(dialog).to_contain_text("Projects/reports.txt")
        with page.expect_response(lambda r: r.url.endswith("/api/runs") and r.request.method == "POST") as queued:
            dialog.get_by_role("button", name="Queue files").click()
        assert queued.value.ok, queued.value.text()
        run_id = queued.value.json()["id"]
        expect(page.get_by_role("button", name="Ask documents")).to_be_visible(timeout=30000)
        run = page.request.get("/api/runs/" + run_id).json()
        assert run["scan_selection"]["run_id"] == key
        assert {Path(item["path"]).name: item["status"] for item in run["items"]} == {
            "reports.txt": "done", "example.zip": "metadata_only",
        }
        page.get_by_role("button", name="Ask documents").click()
        expect(page.get_by_role("button", name=re.compile("^Ask about ·"))).to_contain_text("2 files")
        expect(page.get_by_role("table", name="Recently modified")).to_contain_text("reports.txt")
        page.goto("/files")
        expect(page.get_by_role("button", name="Open file reports.txt")).to_be_visible()
        page.get_by_role("button", name="Thumbnail view").click()
        expect(page.get_by_role("table", name="Folder contents")).to_have_count(0)
        page.goto("/tools")
        page.get_by_role("link", name=re.compile("^Document Q&A")).click()
        expect(page.get_by_role("table", name="Recently modified")).to_contain_text("reports.txt")
        page.get_by_role("tab", name="File types").click()
        page.get_by_role("button", name="Show table").click()
        expect(page.get_by_role("table", name="File types")).to_contain_text(".txt")


def test_run_inspection_pages_files_and_fetches_logs_only_when_opened(isolated_library):
    from osii.domain.processing.jobs import create_run_record, save_run, using_job_store

    _, source, env = isolated_library
    store = Path(env["OSII_ROOT"])
    with using_job_store(store):
        run = create_run_record([source / f"report-{i:04}.pdf" for i in range(240)], source, source, osii_root=store)
        run.update(workflow="intake", status="done", completed=240, operations={"extract": True, "embed": True},
                   started_at="2026-01-03T09:55:00Z", created_at="2026-01-03T09:54:45Z", finished_at="2026-01-03T10:21:00Z",
                   logs=[f"Log entry {i}" for i in range(270)])
        for i, item in enumerate(run["items"]):
            item.update(status="done", steps={"extraction":"done", "embedding":"done"},
                        extractor="local.native-text", embedder="local.hashing", duration_seconds=1.75)
        run["items"][-1].update(status="error", error="No readable pages", steps={"extraction":"error"},
                                extract_error="No readable pages")
        save_run(run)

    with dashboard_page(isolated_library, "run-inspection") as page:
        page.set_viewport_size({"width": 1280, "height": 680})
        requests = []
        page.on("request", lambda request: requests.append(request.url))
        path = "/api/runs/" + run["id"]
        page.goto("/intake/runs/" + run["id"])
        table = page.get_by_role("table", name="Files and processors")
        expect(page.get_by_role("region", name="Failures")).to_contain_text("report-0239.pdf")
        expect(table.get_by_role("row")).to_have_count(26)
        expect(table.get_by_role("row").nth(1)).to_be_in_viewport()
        page.get_by_role("button", name="Next files").click()
        expect(table).to_contain_text("report-0025.pdf")
        page.get_by_role("checkbox", name="Issues only").check()
        expect(table.get_by_role("row")).to_have_count(2)
        expect(table).to_contain_text("report-0239.pdf")
        assert not any(url.endswith(path) or path + "/logs" in url for url in requests)
        page.get_by_text("Run log", exact=True).click()
        log = page.locator("details").filter(has_text="Run log")
        expect(log).to_contain_text("Log entry 269")
        expect(log).not_to_contain_text("Log entry 169")
        log.get_by_role("button", name="Older").click()
        expect(log).to_contain_text("Log entry 169")
        assert any(path + "/logs?limit=100" in url for url in requests)
        assert not any(url.endswith(path) for url in requests)



def test_queue_metadata_inventory_and_target_history(isolated_library):
    from osii.domain.processing.jobs import create_run_record, save_run, using_job_store

    root, source, env = isolated_library
    store = Path(env["OSII_ROOT"])
    folder = source / "Reports"
    folder.mkdir()
    (folder / "summary.txt").write_text("Metadata only")
    (source / "slides.pptx").touch()
    with using_job_store(store):
        for attempt in range(3):
            run = create_run_record([], source, source, osii_root=store)
            run.update(workflow="tool", status="done", tool_id="example.count", tool_label="Field counts",
                       operation="analysis", scope={"scope_type": "collection", "collection_id": "Issue archive"})
            save_run(run)
        run = create_run_record([folder / "summary.txt"], source, source, osii_root=store)
        run.update(workflow="intake", status="done", selection={"source_tree": str(folder)})
        run["items"][0].update(status="done", steps={"extraction": "done"})
        save_run(run)

    with running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env), dashboard_page(
        isolated_library, "queue-scan"
    ) as page:
        page.goto("/queue")
        grid = page.get_by_role("table", name="Processing queue")
        archive = grid.get_by_role("link", name="Issue archive")
        expect(archive).to_have_count(1)
        grid.get_by_role("button", name=re.compile("Show 3 runs")).click()
        expect(archive).to_have_count(3)
        page.reload()
        expect(archive).to_have_count(3)
        page.get_by_role("button", name=re.compile("Run history")).click()
        expect(archive).to_have_count(1)
        page.get_by_role("button", name="Queue library scan", exact=True).click()
        dialog = page.get_by_role("dialog", name="Queue a library scan")
        expect(dialog).to_contain_text(str(source))
        dialog.get_by_role("button", name="Add to Queue").click()
        page.get_by_role("region", name="Library scan").get_by_role("link", name="View scan").click()
        expect(page.get_by_role("heading", name="Scan metadata")).to_be_visible()
        expect(page.get_by_text("Completed", exact=True)).to_be_visible(timeout=15000)
        table = page.get_by_role("table", name="Scanned files")
        expect(table).to_contain_text("slides.pptx")
        expect(table).to_contain_text("summary.txt")
        expect(table).to_contain_text("Reports")
        table.get_by_role("button", name="Size").click()
        expect(table.get_by_role("row").nth(1)).to_contain_text("summary.txt")
        table.get_by_role("button", name="Size").click()
        expect(table.get_by_role("row").nth(1)).to_contain_text("slides.pptx")
        page.get_by_role("button", name=re.compile(r"^\.txt")).click()
        expect(table).not_to_contain_text("slides.pptx")
        page.get_by_role("link", name="Back to queue").click()
        for label in ("File", "Folder", "Collection", "Library"):
            expect(grid.get_by_role("img", name=label, exact=True)).to_be_visible()
        expect(grid.get_by_text("Scan metadata · 2 files")).to_be_visible()
        page.get_by_role("button", name="History", exact=True).click()
        expect(archive).to_have_count(3)


def test_library_scan_waits_for_worker_and_resumes_after_disconnect(isolated_library):
    root, source, env = isolated_library
    (source / "notes.txt").write_text("Synthetic source")
    with dashboard_page(isolated_library, "scan-reconnect") as page:
        page.goto("/queue?stage=scan")
        start = page.get_by_role("button", name="Queue library scan")
        start.click()
        with page.expect_response("**/api/queue/scan") as accepted:
            page.get_by_role("button", name="Add to Queue").click()
        assert accepted.value.status == 202
        key = accepted.value.json()["run_id"]
        scan = page.get_by_role("region", name="Library scan")
        expect(scan).to_contain_text("Queued")
        expect(start).to_have_count(0)
        scan.get_by_role("button", name="Pause scan").click()
        expect(scan).to_contain_text("Paused")
        page.goto("/queue?stage=extraction")
        expect(scan.get_by_role("link", name="View scan")).to_have_attribute("href", f"/intake/runs/{key}")
        scan.get_by_role("button", name="Resume scan").click()
        expect(scan).to_contain_text("Queued")
        offline = source.rename(root / "offline")
        with running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env):
            expect(scan).to_contain_text("Interrupted", timeout=15000)
            offline.rename(source)
            page.reload()
            with page.expect_response(f"**/api/runs/{key}/retry"):
                scan.get_by_role("button", name="Retry unfinished folders").click()
            expect(scan).to_contain_text("Completed", timeout=15000)
            expect(scan).to_contain_text("1 file")
            expect(scan.get_by_role("link", name="View inventory")).to_have_attribute("href", f"/browse?scan={key}")
            assert page.request.get("/api/queue?stage=scan").json()["total"] == 1


def test_queue_step_history_actions_and_bulk_review(isolated_library):
    from osii.domain.processing.jobs import create_run_record, save_run, using_job_store

    _, source, env = isolated_library
    store = Path(env["OSII_ROOT"])
    files = [source / "east" / "notes.txt", source / "west" / "notes.txt"]
    for path in files:
        path.parent.mkdir()
        path.write_text("Synthetic test of same-name files.")
    with using_job_store(store):
        run = create_run_record(files, source, Path(env["UPLOAD_ORIGINALS_ROOT"]), osii_root=store)
        run.update(workflow="intake", status="done", total=2, completed=2)
        run["items"][0].update(status="done", steps={"extraction": "done", "embedding": "error"})
        run["items"][1].update(status="done", steps={"extraction": "done", "embedding": "done"})
        save_run(run)

    with baseline_processors(isolated_library), dashboard_page(isolated_library, "queue-review") as page:
        page.goto("/queue")
        grid = page.get_by_role("table", name="Processing queue")
        rows = grid.get_by_role("link", name="notes.txt")
        expect(rows).to_have_count(2)
        grid.get_by_role("checkbox", name="Select files on this page").check()
        page.get_by_role("combobox", name=re.compile("^Step")).click()
        page.get_by_role("option", name="Embeddings", exact=True).click()
        page.get_by_role("button", name="1 issue", exact=True).click()
        expect(rows).to_have_count(1)
        expect(page).to_have_url(re.compile(r"stage=embedding.*disposition=failed"))
        row_actions = grid.get_by_role("button", name="Actions for notes.txt")
        row_actions.click()
        panel = page.get_by_role("region", name="Actions for notes.txt")
        expect(panel).to_contain_text("east")
        expect(panel.get_by_role("link", name="Run & diagnostics")).to_have_attribute("href", f"/intake/runs/{run['id']}")
        page.keyboard.press("Escape")
        expect(row_actions).to_be_focused()
        page.get_by_role("button", name="Requeue 2 files").click()
        dialog = page.get_by_role("dialog", name="Requeue 2 files")
        dialog.get_by_role("checkbox", name=f"Include {files[1]}").uncheck()
        expect(dialog).to_contain_text("1 of 2 selected")
        with page.expect_response(lambda r: r.url.endswith("/api/runs") and r.request.method == "POST") as queued:
            dialog.get_by_role("button", name="Queue files").click()
        assert queued.value.ok, queued.value.text()
        new_id = queued.value.json()["id"]
        assert page.request.get(f"/api/runs/{new_id}").json()["selection"]["paths"] == [str(files[0])]
        rows.click()
        expect(page).to_have_url(re.compile(f"/intake/runs/{run['id']}$"))
        page.go_back()
        expect(rows).to_have_count(1)
        expect(page.get_by_role("button", name="1 issue", exact=True)).to_have_attribute("aria-pressed", "true")
        page.get_by_role("button", name="Reset filters and sort").click()
        expect(page).to_have_url(re.compile("/queue$"))
        expect(rows).to_have_count(3)


def test_queue_finds_and_resumes_paused_work_with_aligned_rows(isolated_library):
    _, source, _ = isolated_library
    with baseline_processors(isolated_library), dashboard_page(isolated_library, "queue-resume") as page:
        def queue_file(name):
            file = source / name
            file.write_text("Synthetic queue fixture.")
            response = page.request.post("/api/runs", data={
                "queue_paths": [str(file)], "run_extraction": True, "build_embeddings": False,
            })
            assert response.ok, response.text()
            return response.json()["id"]

        run_id = queue_file("quarterly-report.txt")
        queue_file("waiting-notes.txt")
        paused = page.request.post(f"/api/runs/{run_id}/pause", data={})
        assert paused.ok, paused.text()
        page.set_viewport_size({"width": 1380, "height": 650})
        page.goto("/files")
        indicator = page.get_by_role("button", name="Processing status, Worker unavailable")
        expect(indicator).to_be_visible()
        assert indicator.bounding_box()["y"] > 600
        indicator.click()
        activity = page.get_by_role("region", name="Processing activity")
        expect(activity.get_by_text("1 queued · 1 paused")).to_be_visible()
        page.keyboard.press("Escape")
        expect(indicator).to_be_focused()
        page.get_by_role("navigation", name="Main navigation").get_by_role("button", name="Home", exact=True).click()
        expect(indicator).to_be_visible()
        indicator.click()
        activity.get_by_role("link", name="Open Queue").click()
        grid = page.get_by_role("table", name="Processing queue")
        # Wait for navigation before measuring the inline indicator. The
        # previous page keeps its floating button while the route loads.
        expect(grid).to_be_visible()
        expect(indicator).to_be_visible()
        assert indicator.bounding_box()["y"] < 150
        row = grid.get_by_role("row", name=re.compile("quarterly-report.txt"))
        expect(row.get_by_text("Read text", exact=True)).to_be_visible()
        expect(grid.get_by_role("link", name="waiting-notes.txt")).to_be_visible()
        header_box = grid.get_by_role("checkbox", name="Select files on this page").bounding_box()
        row_box = row.get_by_role("checkbox", name="Select quarterly-report.txt").bounding_box()
        assert abs((header_box["x"] + header_box["width"] / 2) - (row_box["x"] + row_box["width"] / 2)) <= 1
        assert row.bounding_box()["height"] <= 29

        page.get_by_role("textbox", name="Find in queue").fill("paused")
        expect(grid.get_by_role("link", name="waiting-notes.txt")).to_have_count(0)
        page.get_by_role("textbox", name="Find in queue").clear()
        expect(grid.get_by_role("link", name="waiting-notes.txt")).to_be_visible()
        page.get_by_role("combobox", name=re.compile(r"^Disposition")).click()
        page.get_by_role("option", name="Paused", exact=True).click()
        expect(grid.get_by_role("link", name="waiting-notes.txt")).to_have_count(0)
        page.set_viewport_size({"width": 410, "height": 650})
        resume = row.get_by_role("button", name="Resume run for quarterly-report.txt")
        resume_box = resume.bounding_box()
        assert resume_box["x"] + resume_box["width"] <= 410
        with page.expect_response(lambda response: response.url.endswith(f"/api/runs/{run_id}/resume")) as resumed:
            resume.click()
        assert resumed.value.ok, resumed.value.text()
        expect(page.get_by_text("Run resumed.", exact=True)).to_be_visible()
        expect(row).to_have_count(0)


def test_advanced_model_check_updates_automatic_intake(isolated_library):
    _, source, _ = isolated_library
    (source / "memo.txt").write_text("A one-file library.")
    with dashboard_page(isolated_library, "intake-model-status") as page:
        probes = []

        def check_model(route):
            probes.append(route.request.post_data_json)
            route.fulfill(json={"ok": True})

        def quick_start(route):
            route.fulfill(json={
                "ready": bool(probes), "flow_id": "quick-start",
                "language": {"state": "ready" if probes else "needs_test", "models": ["writer"], "bundled": False},
                "embedding": {"state": "ready", "models": ["local"], "bundled": True},
            })

        page.route("**/api/intake/quick-start", quick_start)
        page.route("**/api/admin/setup**", lambda route: route.fulfill(json={
            "readiness": {"extractors": [], "synthesizers": [], "enrichers": [], "embedders": []},
            "providers": [{"id": "example", "display_name": "Example", "enabled": True,
                           "base_url": "http://localhost/models", "chat_model": "writer", "default_chat": True}],
        }))
        page.route("**/api/admin/model-providers/example/test-model", check_model)
        page.goto("/intake/advanced")
        expect(page.get_by_text("Test needed", exact=True)).to_be_visible()
        page.get_by_role("button", name="Review library files").click()
        queue = page.get_by_role("button", name="Queue 1 file", exact=True)
        expect(queue).to_be_disabled()
        page.get_by_role("link", name="Check services").click()
        model = page.get_by_role("group", name="Example", exact=True)
        expect(model).to_be_visible()
        assert not probes
        model.get_by_role("button", name="Test", exact=True).click()
        expect(model.get_by_role("status")).to_have_text("Passed")
        page.get_by_role("link", name="Back to intake", exact=True).click()
        expect(queue).to_be_enabled()
        expect(page.get_by_text("Test needed", exact=True)).to_have_count(0)
        assert probes == [{"capability": "chat", "model": "writer"}]


def test_advanced_intake_checks_services_and_flow_before_queuing(isolated_library):
    _, source, _ = isolated_library
    (source / "notes.txt").write_text("Keep this file out of sample tests.")
    with baseline_processors(isolated_library), dashboard_page(isolated_library, "advanced-services") as page:
        requests = []
        page.on("request", lambda request: requests.append(urlsplit(request.url).path) if request.method == "POST" else None)
        page.goto("/intake/advanced")
        page.get_by_role("checkbox", name="Use models").uncheck()
        page.get_by_role("button", name="Review library files").click()
        queue = page.get_by_role("button", name="Queue 1 file", exact=True)
        expect(queue).to_be_enabled()
        page.get_by_role("link", name="Check services").click()
        expect(page).to_have_url(re.compile("/intake/advanced#services$"))
        page.get_by_role("combobox", name="Processor scope").click()
        page.get_by_role("option", name="File", exact=True).click()
        expect(page).to_have_url(re.compile(r"/intake/advanced\?scope=object#services$"))
        reader = page.get_by_role("region", name=re.compile("Python text-layer"))
        expect(reader).to_be_visible()
        assert "/api/intake/preflight" not in requests
        reader.get_by_role("button", name="Test .pdf").click()
        expect(reader.get_by_role("status")).to_have_text("Passed", timeout=15000)
        reader.get_by_role("link", name=re.compile("Configure")).click()
        page.get_by_role("link", name="Back to Services").click()
        expect(page).to_have_url(re.compile(r"/intake/advanced\?scope=object#services$"))
        expect(reader.get_by_role("status")).to_have_text("Passed")
        page.get_by_role("link", name="Choose a flow").click()
        page.get_by_role("link", name="Use Basic", exact=True).click()
        expect(page.get_by_role("combobox", name="Processing flow")).to_contain_text("Basic")
        expect(page.get_by_text("Sample tests · 1 passed · 0 failed")).to_be_visible()
        expect(queue).to_be_enabled()
        assert "/api/processing-flows/bundled/test" not in requests
        page.get_by_role("button", name="Test sample").click()
        report = page.get_by_role("dialog", name="Basic · Test results")
        expect(report).to_be_visible(timeout=20000)
        expect(report).to_contain_text("The flow can process the sample.")
        report.get_by_role("button", name="Close", exact=True).click()
        expect(page.get_by_role("button", name="Results", exact=True)).to_be_visible()
        assert requests.count("/api/resolve") == 1
        assert requests.count("/api/intake/preflight") == 1
        assert requests.count("/api/processing-flows/bundled/test") == 1
        assert "/api/runs" not in requests
        page.get_by_role("link", name="Edit selected flow").click()
        page.get_by_role("button", name="Results", exact=True).click()
        expect(report).to_contain_text("The flow can process the sample.")
        report.get_by_role("button", name="Close", exact=True).click()
        page.get_by_role("link", name="Back to intake").click()
        expect(queue).to_be_enabled()
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        with page.expect_request(lambda r: r.url.endswith("/api/runs") and r.method == "POST") as queued:
            queue.click()
        assert queued.value.post_data_json["processing_flow_id"] == "bundled"
        assert queued.value.post_data_json["queue_paths"] == [str(source / "notes.txt")]


def test_advanced_create_flow_for_custom_type_and_return_to_intake(isolated_library):
    root, _, env = isolated_library
    config = root / "config"
    config.mkdir()
    (config / "processors.toml").write_text("""
version = 1
[tools.spectra]
kind = "extractor"
enabled = true
processor_id = "lab.spectra"
[tools.spectra.capabilities]
file_extensions = [".spectrum"]
""")
    with dashboard_page(isolated_library, "new-flow") as page:
        def setup(route):
            response = route.fetch()
            data = response.json()
            data["readiness"]["extractors"].append({
                "id": "lab.spectra", "kind": "extractor", "display_name": "Spectrum reader",
                "available": True, "descriptor": {"capabilities": {"file_extensions": [".spectrum"]}},
            })
            route.fulfill(response=response, json=data)

        page.route("**/api/admin/setup", setup)
        page.goto("/intake")
        expect(page.get_by_role("link", name="New flow")).to_have_count(0)
        page.get_by_role("button", name="Advanced", exact=True).click()
        page.get_by_role("link", name="New flow", exact=True).click()
        page.get_by_role("textbox", name="Flow name").fill("Spectra")
        save = page.get_by_role("button", name="Save flow", exact=True)
        expect(save).to_be_disabled()
        field = page.get_by_role("textbox", name="Allowed file types")
        field.fill("*.SPECTRUM")
        expect(page.get_by_role("combobox", name=re.compile("^Read text"))).to_contain_text("Spectrum reader")
        with page.expect_response(lambda response: response.request.method == "PUT" and "/processing-flows/" in response.url) as saved:
            save.click()
        assert saved.value.ok, saved.value.text()
        flow = saved.value.json()["flow"]
        assert flow["routes"] == [{"name": "File type", "extensions": [".spectrum"], "extractor": "lab.spectra"}]
        assert not any(flow[key] for key in ("run_synthesis", "run_enrichment", "build_embeddings"))
        expect(page.get_by_role("heading", name="Spectra")).to_be_visible()
        page.get_by_role("link", name="Back to intake").click()
        expect(page.get_by_role("combobox", name="Processing flow")).to_contain_text("Spectra")


def test_intake_warns_only_when_a_worker_has_waiting_work(isolated_library):
    with dashboard_page(isolated_library, "worker-transition") as page:
        activity = {"worker_available": False, "running": 0, "queued": 0, "paused": 0, "runs": []}
        page.route("**/api/queue/activity", lambda route: route.fulfill(json=activity))
        page.goto("/intake")
        warning = page.get_by_text("Worker unavailable. Queued files will wait.")
        expect(page.get_by_role("button", name="Processing status, Queue idle")).to_be_visible()
        expect(warning).to_have_count(0)
        activity["queued"] = 1
        expect(warning).to_be_visible(timeout=7000)
        activity["worker_available"] = True
        expect(warning).to_have_count(0, timeout=7000)


def test_build_split_runs_once_without_changing_library_defaults(isolated_library):
    root, source, env = isolated_library
    folder = source / "Experiments"
    folder.mkdir()
    for name in ("measurements.csv", "notes.txt", "other.bin"):
        (folder / name).write_text("Experiment 42")
    (source / "unrelated.txt").write_text("Outside this folder")
    with baseline_processors(isolated_library), dashboard_page(isolated_library, "build-runs") as page:
        page.goto("/queue")
        page.get_by_role("button", name="Build runs").click()
        builder = page.get_by_role("dialog", name="Build runs")
        builder.get_by_role("button", name="Add folder").click()
        picker = page.get_by_role("dialog", name="Choose subfolder")
        picker.get_by_text("Experiments", exact=True).click()
        expect(picker.get_by_label("Folder path")).to_have_value(str(folder))
        picker.get_by_role("button", name="Use folder and subfolders").click()
        first = builder.get_by_role("region", name="Branch 1")
        first.get_by_role("combobox", name="Reader or flow").click()
        page.get_by_role("option", name=re.compile("Python.*extractor")).first.click()
        expect(builder).to_contain_text("2 of 3 files assigned")
        first.get_by_role("button", name="Split branch").click()
        second = builder.get_by_role("region", name="Branch 2")
        first.get_by_role("combobox", name="File type").click()
        page.get_by_role("option", name=".csv").click()
        second.get_by_role("combobox", name="Reader or flow").click()
        page.get_by_role("option", name="Basic", exact=True).click()
        queue = builder.get_by_role("button", name="Queue 2 runs")
        second.get_by_role("combobox", name="File type").click()
        page.get_by_role("option", name="All types").click()
        expect(queue).to_be_disabled()
        expect(builder).to_contain_text("Overlapping files")
        for branch, extension in ((first, ".csv"), (second, ".txt")):
            branch.get_by_role("combobox", name="File type").click()
            page.get_by_role("option", name=extension).click()
        expect(queue).to_be_enabled()
        expect(builder).to_contain_text("Outside all runs (1)")
        builder.get_by_text("Outside all runs (1)").click()
        expect(builder.get_by_text(str(folder / "other.bin"), exact=True)).to_be_visible()
        (folder / "new.csv").write_text("Added after review")
        attempts = []
        def fail_second_once(route):
            attempts.append(route.request.post_data_json["queue_paths"])
            if len(attempts) == 2:
                route.fulfill(status=409, json={"detail": "Reader configuration changed."})
            else:
                route.continue_()

        page.route("**/api/runs", fail_second_once)
        queue.click()
        expect(builder).to_contain_text("Reader configuration changed.")
        expect(first.get_by_role("combobox", name="Reader or flow")).to_be_disabled()
        builder.get_by_role("button", name="Queue 1 run").click()
        expect(builder).to_contain_text("All runs queued.")
        assert attempts == [[str(folder / "measurements.csv")], [str(folder / "notes.txt")], [str(folder / "notes.txt")]]
        links = builder.get_by_role("link", name="Queued · View run")
        expect(links).to_have_count(2)
        runs = [page.request.get("/api/runs/" + link.get_attribute("href").split("/")[-1]).json() for link in links.all()]
        assert runs[0]["selection"]["paths"] == [str(folder / "measurements.csv")]
        assert runs[0]["operations"]["extractor_overrides"] == {".csv": "local.native-text"}
        assert runs[0]["operations"]["extraction_policy"] == "save_variant"
        assert not any(runs[0]["operations"][key] for key in ("embed", "synthesize", "enrich"))
        assert runs[1]["selection"]["paths"] == [str(folder / "notes.txt")]
        assert runs[1]["processing_flow"]["id"] == "bundled"
        assert not runs[1]["operations"]["extractor_overrides"]


def test_advanced_wiki_is_a_file_enricher_and_never_a_summary_method(isolated_library):
    with dashboard_page(isolated_library, "flow-wiki") as page:
        def setup(route):
            response = route.fetch()
            data = response.json()
            for label, scopes in (("File wiki", ["object"]), ("Collection wiki", ["collection"])):
                data["readiness"]["enrichers"].append({
                    "id": label.lower().replace(" ", "."), "kind": "enricher", "display_name": label,
                    "action": "wiki.write", "available": True,
                    "descriptor": {"operation": "synthesis", "capabilities": {"scope_types": scopes}},
                })
            route.fulfill(response=response, json=data)

        page.route("**/api/admin/setup", setup)
        page.goto("/admin/processing-flows/bundled?from=intake")
        page.get_by_role("combobox", name=re.compile("^Summarize")).click()
        expect(page.get_by_role("option", name="File wiki")).to_have_count(0)
        page.keyboard.press("Escape")
        page.get_by_role("combobox", name=re.compile("^Analyze")).click()
        expect(page.get_by_role("option", name="Collection wiki")).to_have_count(0)
        expect(page.get_by_role("option", name="Compare fields")).to_have_count(0)
        page.get_by_role("option", name="File wiki").click()
        expect(page.get_by_role("combobox", name="Create wiki File wiki")).to_be_visible()
        page.get_by_role("checkbox", name="Synthesizer").uncheck()
        expect(page.get_by_role("checkbox", name="Enricher")).to_be_checked()
        expect(page.get_by_role("combobox", name="Create wiki File wiki")).to_be_enabled()


def test_processor_settings_are_saved_on_a_dedicated_page(isolated_library):
    _, _, env = isolated_library
    with baseline_processors(isolated_library), dashboard_page(isolated_library, "processor-details") as page:
        page.goto("/intake/advanced")
        expect(page.get_by_role("combobox", name="Processing flow")).to_be_visible()
        expect(page.get_by_role("spinbutton", name="chunk chars")).to_have_count(0)
        page.get_by_role("combobox", name="Processing flow").click()
        page.get_by_role("option", name="Basic", exact=True).click()
        page.get_by_role("link", name="Edit selected flow").click()
        expect(page.get_by_role("heading", name="Basic", exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name="Flowchart")).to_be_visible()
        expect(page.get_by_role("textbox", name="Allowed file types")).to_have_value(re.compile(r"\.pdf"))
        description = page.get_by_role("textbox", name="Description", exact=True)
        expect(page.get_by_text("Extractor", exact=True)).to_be_visible()
        expect(page.get_by_role("combobox", name=re.compile(r"^Analyze .*keywords"))).to_be_visible()
        for kind in ("Synthesizer", "Enricher", "Embedder"):
            expect(page.get_by_role("checkbox", name=kind, exact=True)).to_be_checked()
        page.get_by_role("checkbox", name="Synthesizer").uncheck()
        description.fill("Read native text from selected documents.")
        page.get_by_role("button", name="Save flow", exact=True).click()
        expect(page.get_by_role("button", name="Save flow", exact=True)).to_be_disabled()
        page.reload()
        expect(description).to_have_value("Read native text from selected documents.")
        expect(page.get_by_role("checkbox", name="Synthesizer")).not_to_be_checked()
        expect(page.get_by_role("checkbox", name="Enricher")).to_be_checked()
        page.get_by_role("link", name="Settings", exact=True).first.click()
        extractor = "Python text-layer PDF and Office extractor"
        expect(page.get_by_role("heading", name=extractor, exact=True)).to_be_visible()
        detail_url = page.url
        chunk_size = page.get_by_role("form", name="Processing settings").get_by_role("spinbutton", name="chunk chars", exact=True)
        expect(chunk_size).to_have_value("4000")
        chunk_size.fill("4200")
        page.get_by_role("button", name="Save settings", exact=True).click()
        expect(page.get_by_role("alert").get_by_text("Processor settings saved.")).to_be_visible()
        page.reload()
        expect(page).to_have_url(detail_url)
        expect(chunk_size).to_have_value("4200")
        breadcrumbs = page.get_by_role("navigation", name="Breadcrumbs")
        expect(breadcrumbs.locator('[aria-current="page"]')).to_have_text(extractor)
        expect(breadcrumbs.get_by_role("link", name="Intake & Setup", exact=True)).to_have_attribute("href", "/intake/advanced")
        page.get_by_role("link", name="Back to flow").click()
        expect(page.get_by_role("heading", name="Basic", exact=True)).to_be_visible()
        page.get_by_role("link", name="Back to intake").click()
        expect(page).to_have_url(re.compile(r"/intake/advanced$"))
        expect(page.get_by_role("heading", name="Processors", exact=True)).to_have_count(0)
        page.get_by_role("link", name="Check services").click()
        expect(page.get_by_role("heading", name="Processors", exact=True)).to_be_visible()
        page.get_by_role("link", name="Intake & Setup", exact=True).click()
        page.get_by_role("link", name="Model connections", exact=True).click()
        expect(page.get_by_role("button", name="Add connection", exact=True)).to_be_visible()
        page.goto("/admin/processors#processing-flows")
        expect(page).to_have_url(re.compile("/intake/advanced#flows$"))
        expect(page.get_by_role("heading", name="Processing flows")).to_be_visible()
        page.goto("/admin/processors#processors-heading")
        expect(page.get_by_role("heading", name="Processors", exact=True)).to_be_visible()

        page.get_by_role("button", name="Register a processor service").click()
        native_endpoint = env["OSII_PROCESSORS"].split(",")[0]
        page.get_by_role("textbox", name="Running processor URL").fill(native_endpoint)
        page.get_by_role("button", name="Discover and register").click()
        expect(page).to_have_url(re.compile(r"/admin/processors/registered/local\.native-text$"))
        expect(page.get_by_role("textbox", name="Processor address")).to_have_value(native_endpoint)
        page.get_by_role("button", name="Test", exact=True).click()
        expect(page.get_by_role("alert").get_by_text("Sample operation passed.")).to_be_visible()


def test_tool_and_collection_wiki_breadcrumbs_follow_stable_routes(isolated_library):
    _, _, env = isolated_library
    with dashboard_page(isolated_library, "breadcrumbs") as page:
        page.goto("/tools/ask")
        expect(page.get_by_role("heading", name="Document Q&A", exact=True)).to_be_visible()
        for route, label in [
            ("/tools/data", "Data Viewer"),
            ("/search", "Search"),
            ("/chat", "Chat"),
            ("/research", "Create a Report"),
            ("/library-overview", "Analyze Library"),
            ("/tools/collections", "Collection Builder"),
            ("/topics", "Explore Topics"),
            ("/tools/ocr", "OCR Workbench"),
            ("/tools/wikis", "Wikis"),
            ("/tools/wiki", "Create a wiki"),
            ("/tools/read-files", "Read files"),
            ("/tools/summary", "Create a summary"),
            ("/tools/metadata", "Suggest metadata"),
            ("/tools/search-index", "Search index"),
            ("/admin/database", "Database explorer"),
        ]:
            page.goto(route)
            breadcrumbs = page.get_by_role("navigation", name="Breadcrumbs")
            expect(breadcrumbs.get_by_role("link", name="Toolbox")).to_have_attribute("href", "/tools")
            expect(breadcrumbs.locator('[aria-current="page"]')).to_have_text(label)
            expect(page.get_by_role("heading", name=label, level=1, exact=True)).to_be_visible()
            expect(page.get_by_text(re.compile(r"^(Reads|Writes)\b"))).to_have_count(0)

        breadcrumbs.get_by_role("link", name="Toolbox").click()
        expect(page).to_have_url(re.compile(r"/tools$"))
        expect(page.get_by_role("navigation", name="Breadcrumbs")).to_have_count(0)
        navigation = page.get_by_role("navigation", name="Main navigation")
        expect(navigation.get_by_text("Menu", exact=True)).to_have_count(0)
        expect(page.get_by_text("Library-wide processing", exact=True)).to_have_count(0)
        expect(page.get_by_role("link", name="Wikis", exact=True)).to_have_attribute("href", "/tools/wikis")
        expect(navigation.get_by_text("Create a wiki", exact=True)).to_have_count(0)
        expect(page.get_by_role("link", name="Search index", exact=True)).to_have_attribute("href", "/tools/search-index")
        catalog = page.request.get("/api/enrichment-jobs/tools").json()
        for method in catalog["methods"]:
            if method["execution"] != "scope" or method["action"] in {"wiki.write", "metadata.suggest"}:
                continue
            tool = page.get_by_role("link", name=method["label"], exact=True)
            expect(tool).to_be_visible()
            tool.click()
            expect(page.get_by_role("heading", name=method["label"], level=1, exact=True)).to_be_visible()
            expect(page.get_by_role("region", name=re.compile(r"^(Table to analyze|Source documents)$"))).to_be_visible()
            expect(page.get_by_role("region", name=re.compile("^Saved "))).to_be_visible()
            breadcrumbs.get_by_role("link", name="Toolbox").click()
        find = page.get_by_role("searchbox", name="Find a tool")
        find.fill("metadata")
        expect(page.get_by_role("link", name="Wikis", exact=True)).to_have_count(0)
        page.get_by_role("link", name="Suggest metadata", exact=True).click()
        metadata = page.get_by_role("region", name="Document metadata")
        expect(metadata).to_contain_text("Author")
        expect(metadata).to_contain_text("Agency")
        # Local dev services may be running on the usual ports. Exercise both
        # catalog states independently of what this machine discovered.
        endpoint = "**/api/enrichment-jobs/tools"
        methods = []
        page.route(endpoint, lambda route: route.fulfill(json={"methods": methods}))
        page.reload()
        controls = page.get_by_role("region", name="Document text")
        expect(controls).to_contain_text("Connect a metadata processor")
        expect(controls.get_by_role("link", name="Services")).to_have_attribute("href", "/services#processors-heading")
        suggest = controls.get_by_role("button", name="Suggest metadata", exact=True)
        expect(suggest).to_have_count(0)
        methods.append({"id": "test.metadata", "label": "Test reader", "execution": "scope",
                        "action": "metadata.suggest", "scopes": ["object"], "inputs": ["text"],
                        "outputs": ["document_metadata"]})
        page.reload()
        expect(suggest).to_be_disabled()
        page.unroute(endpoint)
        page.goto("/tools/workbench")
        expect(page).to_have_url(re.compile(r"/tools$"))

        response = page.request.post("/api/collections", data={"name": "Inspection notes"})
        assert response.ok, response.text()
        collection_id = response.json()["collection"]["id"]
        store = Path(env["OSII_ROOT"])
        scope = {"scope_type": "collection", "collection_id": collection_id}
        publish_product(store, product_path(store, scope, "inspection-wiki.json"), {
            "artifact_type": "wiki_markdown", "title": "Inspection wiki",
            "markdown": "Original inspection guidance.", "citations": [],
        })
        collection_url = f"/collections/{collection_id}"
        page.goto(collection_url)
        expect(breadcrumbs.locator('[aria-current="page"]')).to_have_text("Inspection notes")
        page.get_by_role("link", name="Wikis", exact=True).click()
        expect(page).to_have_url(re.compile(collection_url + r"/wikis$"))
        expect(breadcrumbs.get_by_role("link", name="Collections", exact=True)).to_have_attribute("href", "/collections")
        expect(breadcrumbs.get_by_role("link", name="Inspection notes")).to_have_attribute("href", collection_url)
        expect(breadcrumbs.locator('[aria-current="page"]')).to_have_text("Wikis")

        expect(page.get_by_text("Original inspection guidance.", exact=True)).to_be_visible()
        page.get_by_role("tab", name="Edit", exact=True).click()
        page.get_by_role("textbox", name="Wiki Markdown").fill("Updated inspection guidance.")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.get_by_text("Updated inspection guidance.", exact=True)).to_be_visible()
        page.reload()
        expect(page.get_by_text("Updated inspection guidance.", exact=True)).to_be_visible()
        expect(page.get_by_role("tab", name="History (2)", exact=True)).to_be_visible()
        breadcrumbs.get_by_role("link", name="Inspection notes").click()
        expect(page).to_have_url(re.compile(collection_url + "$"))
        breadcrumbs.get_by_role("link", name="Collections", exact=True).click()
        expect(page).to_have_url(re.compile(r"/collections$"))


def test_chat_strategy_guide_and_agent_trace(isolated_library):
    _, source, env = isolated_library
    store = Path(env["OSII_ROOT"])
    original = source / "calibration.txt"
    original.write_text("The calibration reference uses three seals.", encoding="utf-8")
    file_id = NativeTextExtractor().extract(
        source_path=original, data_volume_root=source.parent, osii_store=store,
    )["file_id"]
    write_chunk_manifest(store, chunk_size=100, overlap=20)
    build_bm25_index(store)

    with dashboard_page(isolated_library, "chat-agent-trace") as page:
        page.goto("/chat")
        page.get_by_role("button", name="Chat options", exact=True).click()
        page.get_by_role("button", name="RAG strategy guide", exact=True).click()
        guide = page.get_by_role("dialog", name="RAG strategy guide")
        guide.get_by_role("combobox", name="Explain strategy").click()
        page.get_by_role("option", name="Iterative hybrid", exact=True).click()
        expect(guide.get_by_text("Repeat if needed", exact=True)).to_be_visible()
        guide.get_by_role("button", name="Haystack pipeline", exact=True).click()
        expect(guide.get_by_label("Python source code")).to_contain_text("def run(question: Question")
        guide.get_by_role("button", name="Close", exact=True).click()

        question = page.get_by_role("textbox", name="Question")
        question.fill("How many seals does the calibration use?")
        question.press("Tab")
        expect(page.get_by_role("button", name="Send", exact=True)).to_be_focused()
        page.keyboard.press("Enter")
        page.get_by_role("button", name="Inspect agent trace", exact=True).click()
        trace = page.get_by_role("dialog", name="Inspect agent trace")
        trace.get_by_role("button", name=re.compile("BM25 passage ranking")).click()
        expect(trace.get_by_text("source/calibration.txt", exact=True)).to_be_visible()
        with page.expect_download() as download:
            trace.get_by_role("button", name="Download trace JSON").click()
        data = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
        assert data["profile_id"] == "default" and data["stages"]
        trace.get_by_role("button", name="Open source", exact=True).click()
        expect(page).to_have_url(re.compile(f"/files/{file_id}\\?"))


def test_search_results_can_be_reviewed_and_saved_in_collection_builder(isolated_library):
    _, source, env = isolated_library
    store = Path(env["OSII_ROOT"])
    file_ids = {}
    for name, text in {
        "inspection.txt": "Calibration verified across three seals. " * 8,
        "reference.txt": "Calibration reference instructions for the factory.",
        "garden.txt": "Seedlings thrive in rich soil.",
    }.items():
        original = source / name
        original.write_text(text, encoding="utf-8")
        file_ids[name] = NativeTextExtractor().extract(
            source_path=original, data_volume_root=source.parent, osii_store=store,
        )["file_id"]
    write_chunk_manifest(store, chunk_size=100, overlap=20)
    build_bm25_index(store)

    with dashboard_page(isolated_library, "collection-builder") as page:
        page.set_viewport_size({"width": 1280, "height": 640})
        page.goto("/search?q=calibration&mode=lexical")
        page.get_by_role("button", name="Ask about these results").click()
        expect(page.get_by_role("button", name=re.compile("^Ask about ·"))).to_contain_text("2 files")
        table = page.get_by_role("table", name="Recently modified")
        expect(table).to_contain_text("inspection.txt")
        expect(table).to_contain_text("reference.txt")
        expect(table).not_to_contain_text("garden.txt")
        assert page.request.get("/api/collections").json()["collections"] == []
        page.go_back()
        open_builder = page.get_by_role("link", name="Open in Collection Builder", exact=True)
        expect(open_builder).to_be_in_viewport()
        open_builder.click()
        assert sorted(parse_qs(urlsplit(page.url).query)["file_id"]) == sorted([
            file_ids["inspection.txt"], file_ids["reference.txt"],
        ])
        expect(page.get_by_role("heading", name="Collection Builder", exact=True)).to_be_visible()
        picker = page.get_by_role("list", name="Collection file selector")
        expect(picker.get_by_role("checkbox", checked=True)).to_have_count(2)
        expect(picker.get_by_role("checkbox", name=re.compile("garden.txt"))).to_have_count(0)
        assert page.request.get("/api/collections").json()["collections"] == []

        save = page.get_by_role("button", name="Save collection", exact=True)
        expect(save).to_be_in_viewport()
        expect(save).to_be_disabled()
        page.get_by_role("textbox", name="Collection name", exact=True).fill("Calibration notes")
        picker.get_by_role("checkbox", name=re.compile("reference.txt")).click()
        save.click()
        expect(page.get_by_text("Collection saved.", exact=True)).to_be_visible()
        collections = page.request.get("/api/collections").json()["collections"]
        saved = next(collection for collection in collections if collection["name"] == "Calibration notes")
        members = page.request.get(f"/api/collections/{saved['id']}/members").json()["file_ids"]
        assert members == [file_ids["inspection.txt"]]

        page.get_by_role("link", name="View collections", exact=True).click()
        page.get_by_role("link", name="Open Collection Builder", exact=True).click()
        page.get_by_role("textbox", name="Filter names or paths", exact=True).fill("garden")
        expect(picker.get_by_role("checkbox")).to_have_count(1)
        picker.get_by_role("checkbox", name=re.compile("garden.txt")).click()
        page.get_by_role("combobox", name="Save to").click()
        page.get_by_role("option", name="Calibration notes", exact=True).click()
        page.get_by_role("button", name="Add files", exact=True).click()
        expect(page.get_by_text("Documents added to the collection.", exact=True)).to_be_visible()
        members = page.request.get(f"/api/collections/{saved['id']}/members").json()["file_ids"]
        assert set(members) == {file_ids["inspection.txt"], file_ids["garden.txt"]}


def test_setup_build_index_queues_existing_text_without_reopening_intake(isolated_library):
    root, source, env = isolated_library
    file = source / "inspection.txt"
    file.write_text("Inspection records cover thermal seals and copper joints.")

    with (
        baseline_processors(isolated_library),
        running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env),
        dashboard_page(isolated_library, "build-index") as page,
    ):
        queue_directory(page, source, [file.name], "Completed")
        page.set_viewport_size({"width": 1280, "height": 640})
        page.goto("/search")
        page.get_by_role("textbox", name="Search files", exact=True).fill("inspection")
        page.get_by_role("textbox", name="Search files", exact=True).press("Enter")
        expect(page.get_by_role("button", name="Open Match", exact=True).first).to_be_in_viewport()
        expect(page.get_by_role("dialog")).to_have_count(0)
        page.get_by_role("button", name="History", exact=True).click()
        history = page.get_by_role("dialog", name="Search history")
        expect(history.get_by_role("button", name=re.compile(r"^inspection"))).to_be_visible()
        history.get_by_role("button", name="Close", exact=True).click()
        page.get_by_role("button", name="Search options", exact=True).click()
        expect(page.get_by_role("dialog", name="Search options").get_by_role("combobox", name=re.compile("Search mode"))).to_be_visible()
        page.get_by_role("dialog", name="Search options").get_by_role("button", name="Close", exact=True).click()
        expect(page.get_by_role("button", name="Open Match", exact=True).first).to_be_in_viewport()
        page.set_viewport_size({"width": 1380, "height": 900})
        file.rename(root / "offline-inspection.txt")
        page.goto("/intake/advanced")
        page.get_by_role("link", name="Readiness", exact=True).click()
        page.get_by_role("button", name=re.compile(r"^6\. Build index")).click()
        expect(page).to_have_url(re.compile(r"/tools/search-index$"))
        expect(page.get_by_role("heading", name="Search index", exact=True)).to_be_visible()
        expect(page.get_by_text("Connect an embedding model for AI-powered search.", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Build index", exact=True)).to_be_disabled()

        # Exercise the UI's semantic readiness gate with synthetic readiness
        # while the isolated worker performs the real rebuild using local hashing.
        def show_semantic_readiness(route):
            response = route.fetch()
            readiness = response.json()
            readiness["defaults"]["embedder"] = "test.semantic"
            readiness["embedders"].append({
                "id": "test.semantic", "available": True, "model": "test-embedding",
                "display_name": "Test semantic embedder", "detail": "Available", "bundled": False,
            })
            route.fulfill(response=response, json=readiness)

        page.route("**/api/intake/readiness", show_semantic_readiness)
        page.reload()
        expect(page.get_by_text("test-embedding", exact=True)).to_be_visible()
        with page.expect_response(lambda response: response.url.endswith("/api/embeddings/build")
                                  and response.request.method == "POST") as queued:
            page.get_by_role("button", name="Build index", exact=True).click()
        assert queued.value.ok, queued.value.text()
        expect(page).to_have_url(re.compile(r"/queue$"))
        row = page.get_by_role("table", name="Processing queue").get_by_role("row", name=re.compile("Full index rebuild")).filter(
            has=page.get_by_role("link", name=file.name, exact=True)
        )
        expect(row.get_by_text("Completed", exact=True)).to_be_visible(timeout=30_000)
        row.get_by_role("link", name=file.name).click()
        expect(page.get_by_role("table", name="Files and processors")).to_contain_text(file.name)
        expect(page.get_by_role("table", name="Files and processors")).to_contain_text("Embed · Completed · local.hashing")
        run = page.request.get("/api/runs/" + queued.value.json()["run_id"]).json()
        assert run["operations"] == {"extract": False, "embed": True}
        assert run["indexing_status"] == "done"
        assert run["indexing_progress"]["completed_documents"] == 1
        page.get_by_role("link", name="Back to queue").click()
        row.get_by_role("button", name=f"Actions for {file.name}").click()
        actions = page.get_by_role("region", name=f"Actions for {file.name}")
        expect(actions.get_by_role("button", name="Summarize", exact=True)).to_be_enabled()
        actions.get_by_role("button", name="Build embeddings", exact=True).click()
        dialog = page.get_by_role("dialog", name="Build embeddings")
        with page.expect_response(lambda response: response.url.endswith("/api/embeddings/build")
                                  and response.request.method == "POST") as selected:
            dialog.get_by_role("button", name="Queue processing").click()
        assert selected.value.ok, selected.value.text()
        assert selected.value.request.post_data_json["file_ids"] == run["indexing_file_ids"]
        selected_row = page.get_by_role("table", name="Processing queue").get_by_role("row", name=re.compile("Embed selected files"))
        expect(selected_row.get_by_text("Completed", exact=True)).to_be_visible(timeout=30_000)

        page.goto("/tools")
        page.get_by_role("link", name="Keyword frequencies", exact=True).click()
        expect(page.get_by_role("heading", name="Keyword frequencies", exact=True)).to_be_visible()
        page.get_by_role("button", name=re.compile("^Source ·")).click()
        page.get_by_role("button", name="Entire library").click()
        with page.expect_response(lambda response: response.url.endswith("/api/enrichment-jobs/run")
                                  and response.request.method == "POST") as tool:
            page.get_by_role("button", name="Analyze", exact=True).click()
        assert tool.value.ok, tool.value.text()
        page.get_by_role("link", name="View run", exact=True).click()
        expect(page.get_by_role("region", name="Processors and models")).to_contain_text("stats_keywords")
        expect(page.get_by_role("table", name="Files and processors")).to_contain_text(file.name)


def test_compare_lessons_across_agencies(isolated_library):
    from osii.domain.storage.store import ensure_osii_store_layout

    root, _, env = isolated_library
    library = root / ".osii"
    ensure_osii_store_layout(library)
    path = product_path(library, {"scope_type": "root"}, "evidence--example.json")
    publish_product(library, path, {
        "artifact_type": "table",
        "title": "Radio review",
        "columns": [{"key": "lesson", "label": "Lessons Learned"}, {"key": "agency", "label": "Agency"}],
        "rows": [
            {"agency": "City Transit", "lesson": ["Test radios"]},
            {"agency": "City Transit", "lesson": ["Test radios", "Carry batteries", "Carry batteries"]},
            {"agency": "Water Dept.", "lesson": ["Carry batteries"]},
        ],
    })
    with (
        running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env),
        dashboard_page(isolated_library, "analysis") as page,
    ):
        page.goto("/tools")
        page.get_by_role("region", name="Analysis", exact=True).get_by_role("link", name="Compare fields").click()
        expect(page.get_by_role("heading", name="Compare fields")).to_be_visible()
        page.get_by_role("button", name=re.compile("^Source ·")).click()
        page.get_by_role("button", name="Entire library").click()
        run = page.get_by_role("button", name="Analyze", exact=True)
        expect(run).to_be_disabled()
        for label, option in [("Saved table", "Radio review"), ("Count values in", "Lessons Learned"), ("Also count distinct", "Agency")]:
            page.get_by_role("combobox", name=label).click()
            page.get_by_role("option", name=option).click()
        run.click()
        expect(page.get_by_text("Saved", exact=True)).to_be_visible(timeout=15000)
        page.reload()
        page.get_by_role("button", name=re.compile("^Source ·")).click()
        page.get_by_role("button", name="Entire library").click()
        expect(page.get_by_role("button", name="Lessons Learned counts", exact=False)).to_have_attribute("aria-expanded", "true")
        table = page.get_by_role("table", name="Lessons Learned counts")
        expect(table.get_by_role("row", name="Carry batteries")).to_contain_text("City Transit, Water Dept.")
        expect(table.get_by_role("row", name="Test radios").get_by_role("cell").nth(2)).to_have_text("1")
        expect(page.get_by_text("Radio review · revision", exact=False)).to_be_visible()
        table.get_by_role("columnheader", name="Lessons Learned").click()
        table.get_by_role("row", name="Carry batteries").get_by_role("button", name="View rows").click()
        evidence = page.get_by_role("dialog", name="Source rows")
        expect(evidence.get_by_role("row")).to_have_count(3)
        expect(evidence.get_by_text("Water Dept.", exact=True)).to_be_visible()
        evidence.get_by_role("button", name="Close").click()
        page.get_by_role("link", name="View run").click()
        expect(page.get_by_role("region", name="Analysis input")).to_contain_text("Radio review · 3 rows")


def test_toolbox_read_summary_and_wiki_workflows(isolated_library):
    root, source, env = isolated_library
    file = source / "inspection-source.txt"
    file.write_text("The inspection team documented thermal seals and copper joints.", encoding="utf-8")
    port = available_port()
    endpoint = f"http://127.0.0.1:{port}"
    (root / "fixture_wiki.py").write_text("""
from osii.processor_sdk import (
    Artifact, Capability, Enricher, EnrichmentResponse, ProcessorDescriptor,
    ProcessorKind, ProvenanceRef, WikiMarkdownArtifactData, create_processor_app,
)

class FixtureWiki(Enricher):
    descriptor = ProcessorDescriptor(
        name="fixture.inspection-wiki", version="1", display_name="Inspection Wiki",
        description="Test processor", kind=ProcessorKind.ENRICHER, operation="synthesis",
        capabilities=Capability(scope_types=["collection"], output_kinds=["wiki_markdown"], batch_reduction="wiki"),
    )

    def enrich(self, request):
        document = request.scope.documents[0]
        data = WikiMarkdownArtifactData(title="Inspection wiki",
            markdown="## Inspection guidance\\n\\n" + document.text + "\\n\\nSee [" + document.file_id + "].",
            citations=[ProvenanceRef(file_id=document.file_id)])
        return EnrichmentResponse(request_id=request.request_id, processor=self.descriptor,
            artifacts=[Artifact(id="wiki", kind="wiki_markdown", media_type="application/json", standard_data=data)])

app = create_processor_app(FixtureWiki())
""")
    with (
        running_server([sys.executable, "-m", "uvicorn", "fixture_wiki:app", "--port", str(port)],
                       url=endpoint + "/health", cwd=root, env=env),
        baseline_processors(isolated_library, [endpoint]),
        running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env),
        dashboard_page(isolated_library, "toolbox-processes") as page,
    ):
        page.goto("/services")
        enrichers = page.get_by_role("group", name="Enrichers", exact=True)
        synthesizers = page.get_by_role("group", name="Synthesizers", exact=True)
        wiki_service = enrichers.get_by_role("region", name="Inspection Wiki")
        expect(wiki_service.get_by_text("Create wiki", exact=True)).to_be_visible()
        stats = enrichers.get_by_role("region", name="Document statistics and frequent keywords")
        expect(stats.get_by_text("Analyze", exact=True)).to_be_visible()
        preview = synthesizers.get_by_role("region", name=re.compile("Cited source-excerpt preview"))
        expect(preview.get_by_text("Summarize", exact=True)).to_be_visible()
        expect(synthesizers).not_to_contain_text("Inspection Wiki")
        with page.expect_request("**/api/intake/preflight") as check:
            wiki_service.get_by_role("button", name="Test", exact=True).click()
        assert check.value.post_data_json["processors"][0]["kind"] == "enricher"

        page.goto("/tools")
        page.get_by_role("link", name="Read files", exact=True).click()
        page.get_by_role("button", name="Browse files", exact=True).click()
        picker = page.get_by_role("dialog", name="Select files")
        picker.get_by_role("textbox", name="Folder path").fill(str(source))
        picker.get_by_role("button", name="Go", exact=True).click()
        picker.get_by_text(file.name, exact=True).click()
        picker.get_by_role("button", name="Use 1 file", exact=True).click()
        with page.expect_response(lambda response: response.url.endswith("/api/runs")
                                  and response.request.method == "POST") as read:
            page.get_by_role("button", name="Read 1 file", exact=True).click()
        assert read.value.ok, read.value.text()
        read_id = read.value.json()["id"]
        expect(page.get_by_role("heading", level=1).locator("..").get_by_text("Completed", exact=True)).to_be_visible(timeout=30_000)
        completed = page.request.get("/api/runs/" + read_id).json()
        assert completed["operations"]["extract"] and not completed["operations"]["embed"]
        assert completed["operations"]["synthesize"] is None
        file_id = completed["items"][0]["file_id"]

        page.goto("/tools")
        page.get_by_role("link", name="Create a summary", exact=True).click()
        page.get_by_role("button", name=re.compile("^Source ·")).click()
        source_picker = page.get_by_role("dialog", name="Choose a source")
        source_picker.get_by_role("textbox", name="Find sources").fill(file.name)
        source_picker.get_by_role("button").filter(has_text=file.name).first.click()
        with page.expect_response(lambda response: "/api/synthesis/objects/" in response.url
                                  and response.request.method == "POST") as summary:
            page.get_by_role("button", name="Create summary", exact=True).click()
        assert summary.value.ok, summary.value.text()
        expect(page.get_by_role("heading", level=1).locator("..").get_by_text("Completed", exact=True)).to_be_visible(timeout=30_000)

        collection = page.request.post("/api/collections", data={"name": "Inspection team"})
        assert collection.ok, collection.text()
        collection_id = collection.json()["collection"]["id"]
        assert page.request.post(f"/api/collections/{collection_id}/members", data={"file_ids": [file_id]}).ok
        page.goto("/tools")
        page.get_by_role("link", name="Wikis", exact=True).click()
        page.get_by_role("link", name="Create a wiki", exact=True).click()
        page.get_by_role("button", name=re.compile("^Source ·")).click()
        source_picker.get_by_role("textbox", name="Find sources").fill("Inspection team")
        source_picker.get_by_role("button").filter(has_text="Inspection team").click()
        with page.expect_response(lambda response: response.url.endswith("/api/enrichment-jobs/run")
                                  and response.request.method == "POST") as wiki:
            page.get_by_role("button", name="Create wiki", exact=True).click()
        assert wiki.value.ok, wiki.value.text()
        read_wiki = page.get_by_role("link", name="Read wiki", exact=True)
        expect(read_wiki).to_be_visible(timeout=30_000)
        expect(page.get_by_role("link", name="View run", exact=True)).to_have_attribute("href", f"/intake/runs/{wiki.value.json()['run_id']}")
        page.get_by_role("link", name="View run", exact=True).click()
        page.get_by_role("link", name="Read wiki", exact=True).click()
        expect(page.get_by_role("heading", name="Wikis", exact=True)).to_be_visible()
        expect(page.get_by_role("article").get_by_text("The inspection team documented thermal seals and copper joints.", exact=True)).to_be_visible()
        article = page.get_by_role("article")
        expect(article.get_by_role("link", name="Source 1", exact=True)).to_have_attribute("href", f"/files/{file_id}")
        expect(article).not_to_contain_text(file_id)
        page.reload()
        expect(page.get_by_role("article").get_by_role("heading", name="Inspection guidance")).to_be_visible()
        page.get_by_text("Source documents (1)", exact=True).click()
        expect(page.get_by_role("link", name=file.name, exact=True)).to_have_attribute("href", f"/files/{file_id}")
        page.get_by_role("tab", name="Edit", exact=True).click()
        expect(page.get_by_role("textbox", name="Wiki Markdown")).to_be_visible()
        page.get_by_role("link", name="Recent wikis", exact=True).click()
        page.get_by_role("link", name="Inspection team", exact=False).click()
        expect(page.get_by_role("article").get_by_role("heading", name="Inspection guidance")).to_be_visible()

        page.goto("/queue")
        row = page.get_by_role("row").filter(has_text="Inspection Wiki")
        expect(row.get_by_role("img", name=re.compile("^Synthesis · Completed"))).to_be_visible()
        row.get_by_role("button", name="Actions for Inspection team").click()
        actions = page.get_by_role("region", name="Actions for Inspection team")
        actions.get_by_role("button", name="Summarize", exact=True).click()
        summaries = page.get_by_role("dialog", name="Summarize")
        expect(summaries).to_contain_text("Cited source-excerpt preview")
        expect(summaries).not_to_contain_text("Inspection Wiki")
        summaries.get_by_role("button", name="Close").click()

        page.get_by_role("button", name="New run").click()
        dialog = page.get_by_role("dialog", name="New run")
        dialog.get_by_role("button", name=re.compile("^Source ·")).click()
        source_picker.get_by_role("button", name="Collections", exact=True).click()
        source_picker.get_by_role("button").filter(has_text="Inspection team").click()
        dialog.get_by_role("button", name="Create wiki", exact=True).click()
        expect(dialog).to_contain_text("Inspection Wiki")
        expect(dialog).not_to_contain_text("Cited source-excerpt preview")
        # Other installed wiki enrichers can also be available for this scope.
        if dialog.get_by_role("radiogroup", name="Processor").count():
            dialog.get_by_role("radio", name="Inspection Wiki", exact=True).check()
        with page.expect_response(lambda r: r.url.endswith("/api/enrichment-jobs/run") and r.request.method == "POST") as queued:
            dialog.get_by_role("button", name="Queue processing").click()
        assert queued.value.ok, queued.value.text()
        assert queued.value.request.post_data_json["enricher_name"] == "fixture.inspection-wiki"


def test_advanced_api_settings_are_collapsed_and_persist(isolated_library):
    with dashboard_page(isolated_library, "advanced-api-settings") as page:
        page.route("**/api/admin/model-providers/discover", lambda route: route.fulfill(json={
            "models": [{"id": "fixture-chat", "capabilities": ["chat"]}],
        }))
        page.goto("/admin/processors?view=advanced")
        page.get_by_role("button", name="Add connection", exact=True).click()
        dialog = page.get_by_role("dialog", name="Add connection")
        dialog.get_by_role("textbox", name="Connection name").fill("Test gateway")
        dialog.get_by_role("textbox", name="Endpoint URL").fill("https://test-gateway.invalid/v1")
        rpm = dialog.get_by_role("spinbutton", name="Requests / minute", exact=True)
        expect(rpm).to_be_hidden()
        dialog.get_by_text("Advanced API settings", exact=True).click()
        rpm.fill("15")
        dialog.get_by_role("spinbutton", name="Concurrent requests", exact=True).fill("2")
        dialog.get_by_role("spinbutton", name="Temperature", exact=True).fill("0.4")
        with page.expect_response(lambda response: response.request.method == "PUT"
                                  and "/api/admin/model-providers/" in response.url) as saved:
            dialog.get_by_role("button", name="Save and check", exact=True).click()
        assert saved.value.ok, saved.value.text()
        advanced = saved.value.json()["provider"]["advanced"]
        assert advanced == {"limits": {"requests_per_minute": 15, "max_concurrent_requests": 2},
                            "chat": {"temperature": 0.4}}
        expect(page.get_by_text("Saved · Connected", exact=True)).to_be_visible()
        page.get_by_role("button", name="Done", exact=True).click()
        page.reload()
        page.get_by_text("Test gateway", exact=True).locator("xpath=../../..").get_by_role("button", name="Configure").click()
        reopened = page.get_by_role("dialog", name="Configure connection")
        saved_rpm = reopened.get_by_role("spinbutton", name="Requests / minute", exact=True)
        expect(saved_rpm).to_be_hidden()
        reopened.get_by_text("Advanced API settings", exact=True).click()
        expect(saved_rpm).to_have_value("15")


def test_simple_intake_requires_tests_only_for_optional_model_processing(isolated_library):
    root, source, env = isolated_library
    text = source / "inspection.txt"
    text.write_text("Inspection records cover thermal seals and copper joints.")
    damaged = source / "damaged.pdf"
    damaged.write_bytes(b"%PDF-1.7\nThis is an intentionally invalid PDF fixture.\n")
    unknown = source / "sensor-export.bin"
    unknown.write_bytes(b"\x00\x01\x02\xff")
    image = source / "inspection.png"
    scan = source / "scanned-inspection.pdf"
    with pymupdf.open() as document:
        page_image = document.new_page(width=600, height=175)
        page_image.insert_text((35, 95), "Inspection records", fontsize=28)
        page_image.get_pixmap(dpi=150).save(image)
    with pymupdf.open() as document:
        scan_page = document.new_page(width=600, height=175)
        scan_page.insert_image(scan_page.rect, filename=image)
        assert not scan_page.get_text().strip()
        document.save(scan)
    model_port, bridge_port = available_port(), available_port()
    endpoint = f"http://127.0.0.1:{model_port}/v1"
    bridge = f"http://127.0.0.1:{bridge_port}"
    env.update(OSII_MODEL_BRIDGE_URL=bridge, OSII_MODEL_BRIDGE_PORT=str(bridge_port),
               OSII_ENV_FILE=str(root / "secrets.env"), OSII_ALLOW_LOCAL_CONFIG_WRITES="true")
    (root / "fixture_models.py").write_text(r"""
from fastapi import FastAPI, HTTPException, Request
app = FastAPI()
calls = []

@app.get("/health")
def health():
    return {"ok": True}

@app.get("/calls")
def counts():
    return calls

@app.get("/v1/models")
def models():
    return {"data": [{"id": "fixture-writing"}, {"id": "fixture-vectors"}, {"id": "fixture-broken"}]}

@app.post("/v1/embeddings")
async def embeddings(request: Request):
    body = await request.json()
    calls.append(("embedding", body["model"]))
    if body["model"] != "fixture-vectors":
        raise HTTPException(400, "This model cannot embed")
    return {"model": body["model"], "data": [{"index": i, "embedding": [1.0, 0.5, 0.25]} for i, _ in enumerate(body["input"])]}

@app.post("/v1/chat/completions")
async def chat(request: Request):
    body = await request.json()
    calls.append(("chat", body["model"]))
    if body["model"] != "fixture-writing":
        raise HTTPException(400, "This model cannot generate text")
    prompt = str(body["messages"])
    if "document_type" in prompt:
        content = '{"descriptive_title":{"value":"Inspection records"},"title":{},"author":{},"date":{},"agency":{},"document_type":{}}'
    else:
        content = "# Inspection records\nThese documents cover inspections."
    return {"choices": [{"message": {"content": content}}]}
""")
    services = DASHBOARD.parents[1] / "osii-core" / "services"
    ocr_port = available_port()
    ocr_url = f"http://127.0.0.1:{ocr_port}"
    (root / "fixture_ocr.py").write_text(f"""
import shutil
import sys
sys.path.insert(0, {str(services / 'local-tesseract')!r})
from osii_local_tesseract import main
app = main.app

if shutil.which("tesseract") is None:
    def ocr_fixture(*args, **kwargs):
        return {{"text": "Inspection records", "regions": [], "page_width": 600, "page_height": 175}}
    main.LocalTesseractPageExtractor._ocr_page = staticmethod(ocr_fixture)
""")
    command = [sys.executable, "-m", "uvicorn", "osii_model_provider_bridge.main:app",
               "--app-dir", str(services / "model-provider-bridge"), "--port", str(bridge_port)]
    with (
        running_server([sys.executable, "-m", "uvicorn", "fixture_ocr:app", "--port", str(ocr_port)],
                       url=ocr_url + "/health", cwd=root, env=env),
        baseline_processors(isolated_library, [ocr_url]),
        running_server([sys.executable, "-m", "uvicorn", "fixture_models:app", "--port", str(model_port)],
                       url=f"http://127.0.0.1:{model_port}/health", cwd=root, env=env),
        running_server(command, url=bridge + "/health", cwd=root, env=env),
        running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env),
        dashboard_page(isolated_library, "quick-intake") as page,
    ):
        page.goto("/intake")
        expect(page.get_by_role("button", name="Intake & Setup", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Setup", exact=True)).to_have_count(0)
        expect(page.get_by_role("navigation", name="Advanced options")).to_have_count(0)
        expect(page.get_by_role("button", name="Choose files or folder", exact=True)).to_be_visible()
        expect(page.get_by_role("checkbox", name="Use models")).to_be_checked()
        expect(page.get_by_role("button", name="Connect a model", exact=True)).to_be_visible()
        expect(page.get_by_text("Test needed")).to_have_count(0)
        blocked = page.request.post("/api/runs", data={"processing_flow_id": "quick-start", "queue_paths": [str(text)]})
        assert blocked.status == 409, blocked.text()

        page.get_by_role("button", name="Advanced", exact=True).click()
        expect(page.get_by_role("link", name="Model connections", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Add connection", exact=True)).to_have_count(0)
        expect(page.get_by_role("checkbox", name="Use models")).to_be_checked()
        expect(page.get_by_role("button", name="Connect a model", exact=True)).to_be_visible()
        choose_intake(page, "Choose files")
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_role("textbox", name="Folder path", exact=True)).to_have_value(str(source))
        expect(dialog.get_by_role("button", name="Parent folder", exact=True)).to_be_disabled()
        dialog.get_by_text(text.name, exact=True).click()
        dialog.get_by_text(damaged.name, exact=True).click()
        dialog.get_by_text(unknown.name, exact=True).click()
        dialog.get_by_text(image.name, exact=True).click()
        dialog.get_by_text(scan.name, exact=True).click()
        dialog.get_by_role("button", name="Use 5 files", exact=True).click()
        page.get_by_role("button", name="Simple", exact=True).click()
        process = page.get_by_role("button", name="Process 5 files", exact=True)
        expect(process).to_be_disabled()

        page.get_by_role("button", name="Connect a model", exact=True).click()
        connect = page.get_by_role("dialog", name="Connect a model")
        expect(connect.get_by_role("button", name="Chat & writing")).to_have_attribute("aria-pressed", "true")
        connect.get_by_role("button", name="AI-powered search").click()
        connect.get_by_role("combobox", name="Connection").click()
        page.get_by_role("option", name="OpenRouter", exact=True).click()
        expect(connect.get_by_role("textbox", name="Endpoint URL")).to_have_count(0)
        connect.get_by_label("API key").fill("unused-placeholder")
        connect.get_by_role("combobox", name="Connection").click()
        page.get_by_role("option", name="Other OpenAI-compatible provider").click()
        expect(connect.get_by_label("API key")).to_have_value("")
        connect.get_by_role("textbox", name="Endpoint URL").fill(endpoint)
        connect.get_by_label("API key").fill("fixture-key-original")
        connect.get_by_role("button", name="Find models", exact=True).click()
        connect.get_by_role("combobox", name="Model", exact=True).click()
        page.get_by_role("option", name="fixture-vectors", exact=True).click()
        connect.get_by_role("button", name="Save and test", exact=True).click()
        expect(connect).to_have_count(0)
        expect(process).to_be_enabled()

        page.get_by_role("button", name="Connect model for Chat & writing", exact=True).click()
        connect = page.get_by_role("dialog", name="Connect a model")
        connect.get_by_role("combobox", name="Connection", exact=True).click()
        page.get_by_role("option", name=endpoint).click()
        connect.get_by_role("button", name="Find models", exact=True).click()
        connect.get_by_role("combobox", name="Model", exact=True).click()
        page.get_by_role("option", name="fixture-broken", exact=True).click()
        connect.get_by_role("button", name="Save and test", exact=True).click()
        expect(connect.get_by_role("alert")).to_contain_text("400")
        assert page.request.get("/api/intake/quick-start").json()["flow_id"] == "quick-start:embedding"
        connect.get_by_role("combobox", name="Model", exact=True).click()
        page.get_by_role("option", name="fixture-writing", exact=True).click()
        connect.get_by_role("button", name="Save and test", exact=True).click()
        expect(connect).to_have_count(0)

        expect(process).to_be_enabled()
        calls_url = f"http://127.0.0.1:{model_port}/calls"
        calls = page.request.get(calls_url).json()
        page.reload()
        expect(process).to_be_enabled()
        assert page.request.get(calls_url).json() == calls

        with page.expect_response(lambda response: response.url.endswith("/api/runs")
                                  and response.request.method == "POST") as queued:
            process.click()
        assert queued.value.ok, queued.value.text()
        id = queued.value.json()["id"]
        expect(page).to_have_url(re.compile(f"/intake/runs/{id}$"))
        run_header = page.get_by_role("heading", level=1).locator("..")
        page.get_by_text("Run log", exact=True).click()
        log = page.locator("details").filter(has_text="Run log")
        expect(run_header.get_by_text("Completed with issues", exact=True)).to_be_visible(timeout=30_000)
        expect(log).to_contain_text("Extractor 'local.native-text' failed for damaged.pdf")
        expect(log).to_contain_text("No embedded PDF text was found")
        expect(log).to_contain_text("No built-in reader for .bin")
        run = page.request.get("/api/runs/" + id).json()
        assert run["processing_flow"]["id"] == "quick-start"
        assert run["indexing_status"] == "done"
        good = next(item for item in run["items"] if item["status"] == "done")
        assert good["steps"]["synthesizer"] == "done"
        for name in (image.name, scan.name):
            ocr = next(item for item in run["items"] if item["display"].endswith(name))
            assert ocr["status"] == "done" and ocr["extractor"] == "local.tesseract-page-ocr", ocr["error"]
            assert ocr["file_id"] in run["indexing_file_ids"]
            ocr_text = Path(env["OSII_ROOT"]) / "objects" / ocr["file_id"] / "text.txt"
            assert "Inspection records" in ocr_text.read_text(encoding="utf-8")
        metadata = next(item for item in run["items"] if item["status"] == "metadata_only")
        assert metadata["file_id"] not in run["indexing_file_ids"]
        expect(page.get_by_role("row", name=re.compile(unknown.name))).to_contain_text("Added without text")
        bundle = Path(env["OSII_ROOT"]) / "objects" / metadata["file_id"]
        assert (bundle / "meta.toml").is_file() and not (bundle / "text.txt").exists()
        catalog = page.request.get("/api/catalog/files?status=metadata_only").json()
        assert any(item["file_id"] == metadata["file_id"] for item in catalog["items"])
        shutil.copyfile(SAMPLE, damaged)
        page.get_by_role("button", name="Retry reading", exact=True).click()
        expect(page.get_by_role("button", name="Retry failed files", exact=True)).to_have_count(0)
        expect(page.get_by_role("heading", name="Failures", exact=True)).to_have_count(0, timeout=30_000)
        expect(run_header.get_by_text("Completed", exact=True)).to_be_visible(timeout=30_000)
        rerun = page.request.get("/api/runs/" + id).json()
        assert sorted(item["status"] for item in rerun["items"]) == ["done"] * 4 + ["metadata_only"]
        assert rerun["completed"] == 5
        assert next(item for item in rerun["items"] if item["file_id"] == good["file_id"])["finished_at"] == good["finished_at"]
        assert next(item for item in rerun["items"] if item["file_id"] == metadata["file_id"])["finished_at"] == metadata["finished_at"]

        scanned_id = next(item["file_id"] for item in run["items"] if item["display"].endswith(scan.name))
        page.goto("/files/" + scanned_id)
        expect(page.get_by_role("heading", name="Original file", exact=True)).to_be_visible()
        page.get_by_role("button", name="Choose document view").click()
        text_version = page.get_by_role("menuitem", name="local.tesseract-page-ocr Primary", exact=True)
        text_version.click()
        expect(page.get_by_role("button", name="Current text", exact=True)).to_have_count(0)
        expect(page.get_by_role("button", name="Edit Text", exact=True)).to_have_count(0)
        expect(page.get_by_text("Inspection records", exact=True)).to_be_visible()
        page.get_by_role("button", name="Choose document view").click()
        page.get_by_role("menuitem", name="Keywords", exact=True).click()
        expect(page.get_by_role("list", name="Keywords", exact=True)).to_contain_text("inspection")
        expect(page.get_by_role("table", name="Document statistics and keywords")).to_have_count(0)

        page.goto("/tools/ocr?file_id=" + scanned_id)
        page.get_by_role("button", name="Edit Text", exact=True).click()
        page.get_by_role("textbox", name="Edit segment text", exact=True).fill("Corrected inspection records")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.get_by_role("button", name="Edit Text", exact=True)).to_be_visible()
        page.goto("/files/" + scanned_id)
        page.get_by_role("button", name="Choose document view").click()
        text_version.click()
        expect(page.get_by_text("Corrected inspection records", exact=True)).to_be_visible()

        secret = root / "secrets.env"
        secret.write_text(secret.read_text().replace("fixture-key-original", "fixture-key-replaced"))
        page.goto("/intake")
        expect(page.get_by_role("button", name="Choose files or folder", exact=True)).to_be_visible()
        page.get_by_role("button", name="Show saved models").click()
        expect(page.get_by_text("Test needed").first).to_be_visible()
        assert not page.request.get("/api/intake/quick-start").json()["ready"]


def test_office_preview_file_products_queue_recovery_chat_and_report_download(isolated_library):
    from zipfile import ZipFile

    from osii.domain.processing.jobs import create_run_record, save_run, using_job_store
    from osii.extraction.common import init_doc_context, record_source_metadata

    _, source_dir, env = isolated_library
    store = Path(env["OSII_ROOT"])
    slides = source_dir / "slides.pptx"
    with pymupdf.open() as document:
        thumbnail = document.new_page(width=1, height=1).get_pixmap().tobytes("png")
    with ZipFile(slides, "w") as archive:
        archive.writestr("docProps/thumbnail.png", thumbnail)
    context = init_doc_context(slides, source_dir.parent)
    record_source_metadata(store, context, "Browser fixture")
    failed = source_dir / "failed.pdf"
    failed.write_bytes(b"Synthetic bad PDF")
    with using_job_store(store):
        run = create_run_record([failed], source_dir, Path(env["UPLOAD_ORIGINALS_ROOT"]), osii_root=store)
        run.update(workflow="intake", status="done", total=1, completed=1)
        run["items"][0].update(status="error", error="Could not read PDF", steps={"extraction": "error"})
        save_run(run)

    with dashboard_page(isolated_library, "previews-and-recovery-trace") as page:
        page.goto("/files")
        health = page.get_by_role("region", name="Library health")
        expect(health).to_contain_text("Text 0/1")
        expect(health).to_contain_text("1 file needs attention")
        image = page.get_by_role("img", name="slides.pptx thumbnail")
        expect(image).to_be_visible()
        page.wait_for_function("document.querySelector('img[alt=\"slides.pptx thumbnail\"]')?.naturalWidth === 1")
        page.get_by_role("button", name="Open file slides.pptx").click()
        page.get_by_role("button", name="Choose document view").click()
        page.get_by_role("menuitem", name="Summary", exact=True).click()
        expect(page.get_by_text("No summary saved.")).to_be_visible()
        expect(page.get_by_role("button", name="Document metadata", exact=True)).to_have_count(0)
        page.goto(f"/files/{context['file_id']}?product=metadata")
        expect(page.get_by_role("heading", name="File details", exact=True)).to_be_visible()
        details = page.get_by_role("button", name="File details", exact=True)
        details.click()
        expect(details).to_have_attribute("aria-expanded", "false")
        page.reload()
        expect(details).to_have_attribute("aria-expanded", "false")

        page.goto("/files")
        page.evaluate("localStorage.setItem('osii:intake-files', JSON.stringify([{path: 'existing.txt', name: 'existing.txt'}]))")
        health.get_by_role("button", name="Review files for a new run").click()
        expect(page.get_by_role("button", name="Advanced", exact=True)).to_have_attribute("aria-pressed", "true")
        saved = page.evaluate("JSON.parse(localStorage.getItem('osii:intake-files')).map(file => file.name)")
        assert saved == ["existing.txt", failed.name]

        page.goto("/chat")
        question = page.get_by_role("textbox", name="Question")
        prompt = "What are the main themes in this library?"
        tips = page.get_by_role("button", name="Quick tips", exact=True)
        expect(tips).to_have_attribute("aria-expanded", "true")
        page.get_by_role("button", name=prompt, exact=True).click()
        expect(question).to_have_value(prompt)
        expect(question).to_be_focused()
        expect(tips).to_have_attribute("aria-expanded", "false")
        options = page.get_by_role("button", name="Chat options", exact=True)
        options.click()
        expect(page.get_by_role("combobox", name="RAG strategy")).to_be_visible()
        options.click()
        page.route("**/api/chat", lambda route: route.fulfill(json={
            "answer": "\n\n".join(["A long answer about the synthetic file."] * 90),
            "provider": "fixture", "citations": [],
        }))
        page.get_by_role("button", name="Send").click()
        log = page.get_by_role("log", name="Conversation")
        expect(log.get_by_text("A long answer about the synthetic file.").last).to_be_attached()
        assert log.evaluate("(pane) => pane.scrollHeight > pane.clientHeight && pane.scrollTop > 0")
        expect(question).to_be_in_viewport()
        expect(page.get_by_role("button", name="Recent questions", exact=True)).to_have_count(0)
        page.get_by_role("button", name="History", exact=True).click()
        page.get_by_role("dialog", name="Chats in this library").get_by_role("button", name="Reuse", exact=True).click()
        expect(question).to_have_value(prompt)
        expect(question).to_be_focused()

        report = {
            "markdown": "# Intake status\n\nReport with saved draft text.",
            "sources": [], "warnings": [], "provider": "fixture", "model": None,
            "documents_in_scope": 1, "documents_sampled": 1, "format": "markdown",
            "scope": {"scope_type": "object", "file_id": context["file_id"]}, "prompt": "Test a saved draft",
        }
        page.evaluate("(report) => sessionStorage.setItem('osii:research:v1:local', JSON.stringify({ ...report, report }))", report)
        page.goto("/research")
        with page.expect_download() as download:
            page.get_by_role("button", name="Download report", exact=True).click()
        assert download.value.suggested_filename == "report-Intake-status.md"
        assert "Report with saved draft text." in Path(download.value.path()).read_text(encoding="utf-8")


def test_services_processor_model_override_and_reset(isolated_library):
    root, _, _ = isolated_library
    config = root / "config"
    config.mkdir()
    server = f"http://127.0.0.1:{available_port()}"
    (config / "processors.toml").write_text(f"""
version = 1
[tools.wiki]
kind = "enricher"
enabled = true
processor_id = "fixture.wiki"
display_name = "Fixture wiki"
runtime.endpoint = "{server}"
model_access.mode = "gateway"
model_requirements.chat = "required"
[processor_models."openai.synthesizer"]
synthesis = "custom"
""")
    (config / "models.toml").write_text(f"""
version = 1
[defaults]
chat = "shared"
synthesis = "shared"
embedding = "vectors"
[models.shared]
model = "writer-a"
type = "openai-compatible"
base_url = "{server}/v1"
display_name = "Shared provider"
capabilities = ["chat", "synthesis"]
[models.custom]
model = "writer-b"
type = "openai-compatible"
base_url = "{server}/v1"
display_name = "Second provider"
capabilities = ["chat", "synthesis"]
[models.vectors]
model = "search-only"
type = "openai-compatible"
base_url = "{server}/v1"
capabilities = ["embedding"]
""")
    with dashboard_page(isolated_library, "processor-models") as page:
        page.goto("/intake")
        expect(page.get_by_text("Default · writer-a", exact=True)).to_be_visible()
        page.get_by_role("link", name="Writing override · writer-b").click()
        expect(page).to_have_url(re.compile("/services$"))
        writing = page.get_by_role("button", name=re.compile("Writing model for Fixture wiki"))
        expect(writing).to_contain_text("writer-a · Shared provider")
        expect(writing).to_contain_text("Default")
        writing.click()
        expect(page.get_by_role("menuitemradio", name=re.compile("search-only"))).to_have_count(0)
        page.get_by_role("menuitemradio", name="writer-b · Second provider").click()
        expect(writing).to_contain_text("Override")
        page.reload()
        expect(writing).to_contain_text("writer-b · Second provider")
        page.get_by_role("link", name="Configure Fixture wiki").click()
        expect(page.get_by_role("heading", name="Models", exact=True)).to_be_visible()
        expect(writing).to_contain_text("Override")
        page.get_by_role("link", name="Back to Services").click()
        page.set_viewport_size({"width": 390, "height": 820})
        writing.click()
        page.get_by_role("menuitemradio", name=re.compile("^Use default")).click()
        expect(writing).to_contain_text("Default")
        expect(writing).to_contain_text("writer-a · Shared provider")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_services_group_processor_kinds_and_keep_test_results_on_their_rows(isolated_library):
    def reader(name):
        return {"id": name, "display_name": name, "base_url": f"http://localhost/{name}",
                "available": True, "descriptor": {"capabilities": {
                    "file_extensions": [".pdf", ".png"], "scope_types": ["object"],
                }}}

    summary = {
        "readiness": {"extractors": [reader("First"), reader("Second")],
                      "synthesizers": [], "enrichers": [], "embedders": []},
        "providers": [{"id": "local", "display_name": "Local models", "enabled": True,
                       "base_url": "http://localhost/models", "chat_model": "writer",
                       "embedding_model": "vectors"}],
    }
    failure = {"ok": False, "detail": "Reader unavailable", "diagnostics": {"error": "Timeout"}}
    with dashboard_page(isolated_library, "service-groups") as page:
        page.route("**/api/admin/setup**", lambda route: route.fulfill(json=summary))
        page.route("**/api/admin/processors", lambda route: route.fulfill(json={"processors": []}))
        page.route("**/api/enrichment-jobs/tools", lambda route: route.fulfill(json={"methods": []}))
        page.route("**/api/intake/preflight", lambda route: route.fulfill(json={"results": [failure]}))
        page.add_init_script("""Object.defineProperty(navigator, "clipboard", {
            value: {writeText: async text => { window.copied = text; }}
        })""")
        page.goto("/services")
        readers = page.get_by_role("group", name="Extractors", exact=True)
        expect(readers.get_by_role("region")).to_have_count(2)
        expect(readers.get_by_text("Read text", exact=True)).to_have_count(2)
        models = page.get_by_role("group", name="Local models", exact=True)
        expect(models.get_by_role("region")).to_have_count(2)
        first = readers.get_by_role("region", name="First")
        second = readers.get_by_role("region", name="Second")
        test = second.get_by_role("button", name="Test .pdf")
        assert test.bounding_box()["x"] == models.get_by_role("button", name="Test").first.bounding_box()["x"]
        test.click()
        expect(second.get_by_role("status")).to_have_text("Failed")
        expect(first.get_by_role("status")).to_have_text("Connected")
        expect(second).to_contain_text("Reader unavailable")

        page.set_viewport_size({"width": 390, "height": 844})
        expect(second.get_by_role("link", name="Configure Second")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        second.get_by_role("button", name="Copy details").click()
        assert json.loads(page.evaluate("window.copied")) == {
            "service": "Second", "url": "http://localhost/Second", "result": failure,
        }


def test_switch_local_library_and_check_services(isolated_library):
    root, _, env = isolated_library
    other = root / "Local archive"
    other.mkdir()
    with baseline_processors(isolated_library), dashboard_page(isolated_library, "library-switch") as page:
        page.goto("/libraries")
        page.get_by_role("button", name="Add library", exact=True).click()
        dialog = page.get_by_role("dialog", name="Add library")
        dialog.get_by_label("Document folder").fill(str(other))
        dialog.get_by_label("Library name").fill("Archive")
        dialog.get_by_role("button", name="Telescope").click()
        dialog.get_by_role("button", name="Violet").click()
        page.evaluate('localStorage.setItem("osii:intake-folder", JSON.stringify({path:"/other",collectionName:"Old"}))')
        dialog.get_by_role("button", name="Add and open", exact=True).click()
        expect(page).to_have_url(re.compile("/intake$"))
        expect(page.get_by_text(str(other), exact=True)).to_be_visible()
        expect(page.get_by_text("/other", exact=True)).to_have_count(0)
        expect(page.get_by_text("Worker unavailable. Queued files will wait.")).to_have_count(0)
        expect(page.get_by_role("button", name=re.compile("Scan metadata|Queue library scan"))).to_have_count(0)
        page.get_by_role("link", name="Track progress in Queue").click()
        page.get_by_role("button", name="Queue library scan").click()
        expect(page.get_by_role("dialog", name="Queue a library scan")).to_contain_text(str(other))
        page.get_by_role("button", name="Cancel", exact=True).click()
        row = page.get_by_role("region", name="Archive", exact=True)
        active = page.get_by_role("link", name="Archive", exact=True)
        expect(active).to_contain_text("🔭")
        expect(active).to_have_css("border-left-color", "rgb(112, 70, 177)")
        page.reload()
        expect(active).to_contain_text("🔭")
        active.click()
        expect(row).to_contain_text("Current")
        row.get_by_role("button", name="Edit Archive").click()
        edit = page.get_by_role("dialog", name="Edit library")
        edit.get_by_role("button", name="Rocket").click()
        edit.get_by_role("button", name="Save changes").click()
        expect(active).to_contain_text("🚀")
        expect(active).to_have_css("border-left-color", "rgb(112, 70, 177)")
        page.get_by_role("button", name="Queue", exact=True).click()
        page.get_by_role("link", name="Services", exact=True).click()
        expect(page.get_by_role("heading", name="Services", exact=True)).to_be_visible()
        native = page.get_by_role("region", name=re.compile("Python.*extractor", re.I))
        native.get_by_role("button", name="Test .pdf", exact=True).click()
        expect(native.get_by_text("Passed", exact=True)).to_be_visible()
        page.get_by_label("Processor scope").click()
        page.get_by_role("option", name="Collection", exact=True).click()
        expect(native).to_have_count(0)
        page.get_by_role("button", name="Libraries", exact=True).click()
        page.get_by_role("region", name="My library").get_by_role("button", name="Open").click()
        expect(page.get_by_role("link", name="My library", exact=True)).to_be_visible()


def test_prompt_starters_are_separate_from_keyword_samples(isolated_library):
    with dashboard_page(isolated_library, "prompt-starters") as page:
        term = "project milestone"
        collection = page.request.post("/api/collections", data={"name": "Example reports"}).json()["collection"]
        calls = []
        page.on("request", lambda req: calls.append(req.url) if any(endpoint in req.url for endpoint in
                ("/api/enrichments/", "/api/chat", "/api/research/report")) else None)
        page.route("**/api/enrichments/list", lambda route: route.fulfill(json={"enrichments": [
            {"kind": "file", "name": "batch-results--noun_adjective_ngrams.json", "title": "Phrase keywords"}
        ]}))
        page.route("**/api/enrichments/payload", lambda route: route.fulfill(json={"data": {
            "artifact_type": "scope_batch_run", "keyword_samples": [term],
        }}))
        page.goto("/chat?scope_type=collection&collection_id=" + collection["id"])
        expect(page.get_by_role("button", name="What are the main themes in this collection?")).to_be_visible()
        page.get_by_role("button", name="Where do the sources disagree?").click()
        expect(page.get_by_role("textbox", name="Question")).to_have_value("Where do the sources disagree?")
        assert page.request.get("/api/work-history/chat").json()["total"] == 0

        page.goto("/chat?scope_type=object&file_id=example")
        expect(page.get_by_role("button", name="What is this file about?")).to_be_visible()
        expect(page.get_by_role("button", name="Where do the sources disagree?")).to_have_count(0)

        page.goto("/research")
        page.get_by_role("button", name=re.compile("^Build a timeline")).click()
        expect(page.get_by_label("What should this report explore?")).to_have_value(re.compile("^Build a timeline"))

        page.goto("/search?scope_type=collection&collection_id=" + collection["id"])
        expect(page.get_by_role("button", name="Dates and deadlines")).to_be_visible()
        assert calls == []
        page.get_by_role("button", name="Explore by keyword").click()
        dialog = page.get_by_role("dialog", name="Explore by keyword")
        expect(dialog).to_contain_text("Examples from text batches")
        page.route("**/api/search", lambda route: route.fulfill(json={"query": term, "mode": "hybrid", "results": []}))
        with page.expect_request("**/api/search") as request:
            dialog.get_by_role("button", name=term).click()
        assert request.value.post_data_json["query"] == term
        assert request.value.post_data_json["scope"] == {"scope_type": "collection", "collection_id": collection["id"]}


def test_history_restores_saved_answers_and_reports_without_new_calls(isolated_library):
    with dashboard_page(isolated_library, "local-history") as page:
        page.goto("/chat")
        calls = []

        def answer(route):
            calls.append("chat")
            route.fulfill(json={"answer": "A dated source [1].", "provider": "fixture", "citations": [
                {"filename": "issue.pdf", "file_id": "fixture", "snippet": "A dated source", "page": 1}
            ]})

        page.route("**/api/chat", answer)
        expect(page.get_by_text("Suggested questions", exact=True)).to_be_visible()
        page.get_by_role("textbox", name="Question").fill("Find a date")
        with page.expect_response(lambda r: "/api/work-history/chat/" in r.url and r.request.method == "PUT"):
            page.get_by_role("button", name="Send", exact=True).click()
        page.reload()
        page.get_by_role("button", name="History", exact=True).click()
        history = page.get_by_role("dialog", name="Chats in this library")
        history.get_by_role("button", name=re.compile("^Find a date")).click()
        conversation = page.get_by_role("log", name="Conversation")
        expect(conversation).to_contain_text("A dated source")
        link = conversation.get_by_role("link", name="1", exact=True)
        expect(link).to_have_attribute("target", "_blank")
        expect(link).to_have_attribute("href", re.compile("/files/fixture.*page=1"))
        key = page.request.get("/api/work-history/chat").json()["items"][0]["id"]
        page.goto(f"/chat?saved={key}")
        expect(conversation).to_contain_text("A dated source")
        assert calls == ["chat"]
        page.goto("/research")
        page.route("**/api/research/report", lambda route: route.fulfill(json={
            "markdown": "# Timeline\n\nA saved report.", "sources": [], "warnings": [],
            "model": "fixture", "documents_in_scope": 1, "documents_sampled": 1, "format": "markdown",
        }))
        page.get_by_label("What should this report explore?").fill("Write a timeline")
        with page.expect_response(lambda r: "/api/work-history/report/" in r.url and r.request.method == "PUT"):
            page.get_by_role("button", name="Write report", exact=True).click()
        page.get_by_role("button", name="New report", exact=True).click()
        page.reload()
        page.get_by_role("button", name="Timeline", exact=True).click()
        expect(page.get_by_role("heading", name="Timeline", exact=True)).to_be_visible()


def test_data_viewer_connects_files_memberships_and_catalog(isolated_library):
    from osii.domain.catalog_db import rebuild_catalog
    from osii.domain.scopes.collections import add_documents_to_collection, create_collection
    from osii.domain.storage.folders import write_folder_manifest

    _, source, env = isolated_library
    root = Path(env["OSII_ROOT"])
    for name in ("alpha", "beta"):
        file = source / (name + ".txt")
        file.write_text(name + " inspection", encoding="utf-8")
        extracted = NativeTextExtractor().extract(
            source_path=file, data_volume_root=source.parent, osii_store=root,
        )
    file_id = extracted["file_id"]
    group = create_collection(root, name="Sample group")
    add_documents_to_collection(root, group["id"], [file_id])
    write_folder_manifest(root, "reports", "source", [], [])
    rebuild_catalog(root)

    with dashboard_page(isolated_library, "data-viewer") as page:
        page.goto("/tools")
        page.get_by_role("link", name="Data Viewer", exact=True).click()
        expect(page.get_by_role("heading", name="Data Viewer")).to_be_visible()
        expect(page.get_by_text("SQLite · Read only")).to_be_visible()
        posted = []
        page.on("request", lambda req: posted.append(req.url) if "/admin/database/query" in req.url else None)
        page.get_by_role("tab", name="SQL", exact=True).click()
        editor = page.get_by_role("textbox", name="SELECT query")
        expect(editor).to_have_value(re.compile("FROM .documents."))
        page.get_by_role("button", name="By file type").click()
        expect(editor).to_have_value(re.compile("GROUP BY suffix"))
        assert not posted
        page.get_by_role("button", name="Run SELECT").click()
        results = page.get_by_role("table", name="Query results")
        expect(results).to_contain_text(".txt")
        expect(results.get_by_role("cell", name="2", exact=True)).to_be_visible()
        editor.fill("SELECT name, NULL AS missing FROM collections")
        editor.press("Control+Enter")
        expect(results).to_contain_text("Sample group")
        expect(results.get_by_role("cell", name="NULL", exact=True)).to_be_visible()
        page.get_by_role("tab", name="Records", exact=True).click()
        page.get_by_role("tab", name="SQL", exact=True).click()
        expect(editor).to_have_value("SELECT name, NULL AS missing FROM collections")
        assert len(posted) == 2
        editor.fill("DELETE FROM documents")
        page.get_by_role("button", name="Run SELECT").click()
        expect(page.get_by_role("alert")).to_contain_text("SELECT")
        page.get_by_role("tab", name="Records", exact=True).click()
        page.get_by_role("searchbox", name="Find by name, path or ID").fill("beta.txt")
        records = page.get_by_role("list", name="Records")
        expect(records.get_by_text("alpha.txt", exact=True)).to_have_count(0)
        row = page.get_by_role("region", name="Record details")
        expect(row).to_contain_text(file_id)
        page.evaluate("navigator.clipboard.writeText = async value => { window.testCopy = value; }")
        row.get_by_role("button", name="Copy JSON", exact=True).click()
        expect(row.get_by_role("status")).to_have_text("Copied")
        row.get_by_role("button", name="JSON", exact=True).click()
        expect(row.locator("pre")).to_be_visible()
        assert json.loads(row.locator("pre").inner_text())["filename"] == "beta.txt"
        assert page.evaluate("window.testCopy") == row.locator("pre").inner_text()
        row.get_by_role("link", name="Memberships").click()
        expect(row).to_contain_text(group["id"])
        row.get_by_role("link", name="Collection", exact=True).click()
        expect(row).to_contain_text("Sample group")
        page.get_by_role("combobox", name="Table").click()
        page.get_by_role("option", name="Folders · folders").click()
        expect(row).to_contain_text("folder_id")
        page.goto("/files/" + file_id)
        page.get_by_role("button", name="File details", exact=True).click()
        page.get_by_role("link", name="Inspect record").click()
        expect(row).to_contain_text(file_id)
        expect(records.get_by_text("alpha.txt", exact=True)).to_have_count(0)
        page.get_by_role("link", name="Clear record filter").click()
        expect(records.get_by_text("alpha.txt", exact=True)).to_be_visible()
        page.goto("/admin/database")
        page.get_by_role("link", name="Open Data Viewer").click()
        expect(page.get_by_role("heading", name="Data Viewer")).to_be_visible()


def test_tool_history_across_sources(isolated_library):
    from uuid import uuid4

    with dashboard_page(isolated_library, "tool-history") as page:
        collection = page.request.post("/api/collections", data={"name": "Trail news"}).json()["collection"]
        source = {"scope_type": "collection", "collection_id": collection["id"]}
        for term, scope in [("Older work", {"scope_type": "root"}), ("Trail repairs", source)]:
            path = f"/api/work-history/search/{uuid4()}"
            assert page.request.put(path, data={"title": term, "data": {
                "scope": scope, "response": {"query": term, "mode": "lexical", "results": []},
            }}).ok
            if term == "Older work":
                assert page.request.patch(path, data={"pinned": True}).ok
            else:
                collection_search = path

        errors, calls = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda request: calls.append(urlsplit(request.url).path) if request.method == "POST" else None)
        page.goto("/search")
        expect(page.get_by_role("heading", name="Recent searches")).to_be_visible()
        expect(page.get_by_text("Pinned", exact=True)).to_have_count(0)
        previous = page.get_by_role("button", name="Trail repairs", exact=True)
        expect(previous).to_contain_text("Trail news")
        assert previous.bounding_box()["x"] < page.get_by_role("button", name="Older work", exact=True).bounding_box()["x"]
        previous.click()
        expect(page.get_by_text("Saved results", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name=re.compile("^Search in ·"))).to_contain_text("Trail news")
        # Switching to the pinned result must not request the prior collection
        # snapshot again while the router is updating the scope.
        restored = []
        page.on("request", lambda r: restored.append(r.url)
                if r.method == "GET" and urlsplit(r.url).path == collection_search else None)
        page.get_by_role("button", name="History").click()
        page.get_by_role("dialog").get_by_role("button", name=re.compile("^Older work")).click()
        expect(page.get_by_role("button", name=re.compile("^Search in ·"))).to_contain_text("Processed library")
        expect(page.get_by_role("textbox", name="Search files")).to_have_value("Older work")
        assert not restored
        assert "/api/search" not in calls

        model = dict(alias="demo", model="reader", host="localhost", name="Demo", fingerprint="test", remote=False)
        page.route("**/api/document-qa/models", lambda route: route.fulfill(json={"models": [model]}))
        page.route("**/api/document-qa", lambda route: route.fulfill(json={
            "answer": "A saved answer.", "model": "reader", "panels": [],
        }))
        page.goto("/tools/ask?collection=" + collection["id"])
        question = page.get_by_role("textbox", name="Ask a question")
        question.fill("Where did the trail go?")
        question.press("Enter")
        expect(page.get_by_text("A saved answer.")).to_be_visible()
        page.goto("/tools/ask?library=all")
        history = page.get_by_role("button", name="History", exact=True)
        history.click()
        dialog = page.get_by_role("dialog")
        expect(dialog).to_contain_text("Trail news")
        dialog.get_by_role("button", name=re.compile("^Where did the trail")).click()
        expect(page.get_by_text("A saved answer.")).to_be_visible()
        expect(page.get_by_role("button", name=re.compile("^Ask about ·"))).to_contain_text("Trail news")
        assert calls.count("/api/document-qa") == 1
        page.get_by_role("button", name="Clear conversation").click()
        page.get_by_role("dialog", name="Clear this conversation?").get_by_role("button", name="Clear conversation").click()
        history.click()
        expect(dialog).to_contain_text("No recent activity")
        assert not errors


def test_tool_header_and_topic_history(isolated_library):
    with dashboard_page(isolated_library, "tool-sources") as page:
        collection = page.request.post("/api/collections", data={"name": "Trail news"}).json()["collection"]
        page.route("**/api/topics/map", lambda route: route.fulfill(json={
            "index": {"id": "fixture", "semantic": True}, "points": [], "shown_count": 0,
            "indexed_count": 0, "unindexed_count": 0, "stale_count": 0, "scope_count": 0,
        }))
        for url, title in [("/search", "Search"), ("/chat", "Chat"), ("/research", "Create a Report"),
                           ("/tools/wikis", "Wikis"), ("/tools/wiki", "Create a wiki"), ("/topics", "Explore Topics")]:
            page.goto(url)
            heading = page.get_by_role("heading", name=title, exact=True, level=1)
            picker = page.get_by_role("button", name=re.compile("^(Ask about|Source|Search in|Explore) ·"))
            expect(picker).to_be_visible()
            assert abs(picker.bounding_box()["y"] - heading.bounding_box()["y"]) < 14
            expect(page.get_by_text("Ask about this source", exact=True)).to_have_count(0)
            expect(page.get_by_role("button", name="History", exact=True)).to_be_visible()

        picker.click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_role("button", name="Files", exact=True)).to_have_count(0)
        dialog.get_by_role("button").filter(has_text="Trail news").first.click()
        expect(page).to_have_url(re.compile("collection_id=" + collection["id"]))
        expect(picker).to_contain_text("Trail news")
        expect(page.get_by_text("0 of 0 indexed documents mapped")).to_be_visible()
        page.goto("/topics")
        page.get_by_role("button", name="History", exact=True).click()
        dialog.get_by_role("link").filter(has_text="Trail news").click()
        expect(picker).to_contain_text("Trail news")
        page.set_viewport_size({"width": 390, "height": 820})
        expect(picker).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_full_search_history_and_confirmed_removal(isolated_library):
    from uuid import uuid4

    with dashboard_page(isolated_library, "full-search-history") as page:
        path = "/api/work-history/search"
        for i in range(24):
            text = f"Inspection {i:02}"
            assert page.request.put(f"{path}/{uuid4()}", data={"title": text, "data": {
                "scope": {"scope_type": "root"}, "response": {"query": text, "mode": "lexical", "results": []},
            }}).ok
        calls = []
        page.on("pageerror", lambda error: calls.append(str(error)))
        deleted = set()

        def record_request(request):
            resource = urlsplit(request.url).path
            if request.method == "DELETE":
                deleted.add(resource)
                calls.append("DELETE")
            elif resource in deleted or resource == "/api/search":
                calls.append(f"{request.method} {resource}")

        page.on("request", record_request)
        page.goto("/search")
        page.get_by_role("button", name="Delete Inspection 23").click()
        confirm = page.get_by_role("dialog", name="Remove this search?")
        expect(confirm).to_contain_text("Inspection 23")
        confirm.get_by_role("button", name="Cancel").click()
        expect(page.get_by_role("button", name="Inspection 23", exact=True)).to_be_visible()
        assert not calls
        page.get_by_role("button", name="View all (24)").click()
        history = page.get_by_role("dialog", name="Search history")
        history.get_by_role("button", name=re.compile("^Inspection 04")).scroll_into_view_if_needed()
        expect(history.get_by_role("button", name=re.compile("^Inspection 00"))).to_be_attached()
        history.get_by_role("textbox", name="Find in history").fill("Inspection 00")
        history.get_by_role("button", name=re.compile("^Inspection 00")).click()
        expect(page.get_by_text("Saved results", exact=True)).to_be_visible()
        page.reload()
        expect(page.get_by_text("Saved results", exact=True)).to_be_visible()
        page.get_by_role("button", name="History", exact=True).click()
        history.get_by_role("textbox", name="Find in history").fill("Inspection 00")
        history.get_by_role("button", name="Delete Inspection 00").click()
        expect(confirm).to_be_visible()
        assert not calls
        confirm.get_by_role("button", name="Remove").click()
        expect(history.get_by_text("No matches.")).to_be_visible()
        history.get_by_role("button", name="Close", exact=True).click()
        expect(page.get_by_role("textbox", name="Search files")).to_have_value("")
        page.reload()
        expect(page.get_by_role("button", name="View all (23)")).to_be_visible()
        page.get_by_role("button", name="Delete Inspection 23").click()
        confirm.get_by_role("button", name="Remove").click()
        expect(page.get_by_role("button", name="View all (22)")).to_be_visible()
        assert not page.request.get(path + "?q=Inspection%2000").json()["items"]
        assert calls == ["DELETE", "DELETE"]


def test_search_attempts_and_chat_followup_history(isolated_library):
    with dashboard_page(isolated_library, "history-attempts") as page:
        calls = []
        page.route("**/api/search", lambda route: (
            calls.append("search"), route.fulfill(status=422, json={"detail": "Invalid search terms"})
        ))
        page.goto("/search")
        search = page.get_by_role("textbox", name="Search files")
        search.fill("Tpyos")
        restored = []
        page.on("request", lambda r: restored.append(r.url)
                if r.method == "GET" and "/api/work-history/search/" in r.url else None)
        for _ in range(2):
            with page.expect_response(lambda r: "/api/work-history/search/" in r.url and r.request.method == "PUT"):
                search.press("Enter")
        assert not restored
        page.reload()
        expect(page.get_by_text("Search failed.", exact=False)).to_be_visible()
        attempts = page.request.get("/api/work-history/search").json()
        assert len(attempts["items"]) == 2 and all(item["failed"] for item in attempts["items"])
        assert calls == ["search", "search"]

        page.route("**/api/chat", lambda route: (
            calls.append("chat"), route.fulfill(json={"answer": "A saved reply.", "citations": [], "provider": "fixture"})
        ))
        page.goto("/chat")
        for text in ("Trail access", "Follow up about maintenance"):
            page.get_by_role("textbox", name="Question").fill(text)
            with page.expect_response(lambda r: "/api/work-history/chat/" in r.url and r.request.method == "PUT"):
                page.get_by_role("button", name="Send", exact=True).click()
        collection = page.request.post("/api/collections", data={"name": "Neighborhood notes"}).json()["collection"]
        page.goto("/chat?scope_type=collection&collection_id=" + collection["id"])
        page.get_by_role("button", name="View all (1)").click()
        dialog = page.get_by_role("dialog", name="Chats in this library")
        dialog.get_by_role("textbox", name="Find in history").fill("maintenance")
        dialog.get_by_role("button", name="Reuse", exact=True).click()
        questions = dialog.get_by_role("group", name="Choose a question")
        expect(questions.get_by_role("button")).to_have_count(2)
        questions.get_by_role("button", name="Follow up about maintenance").click()
        draft = page.get_by_role("textbox", name="Question")
        expect(draft).to_have_value("Follow up about maintenance")
        expect(draft).to_be_focused()
        source = page.get_by_role("button", name=re.compile("^Ask about ·"))
        expect(source).to_contain_text("Neighborhood notes")
        expect(page.get_by_role("log", name="Conversation")).not_to_contain_text("Trail access")
        assert calls.count("chat") == 2
        page.get_by_role("button", name="History", exact=True).click()
        dialog.get_by_role("button", name=re.compile("^Trail access")).click()
        expect(page.get_by_role("log", name="Conversation")).to_contain_text("Follow up about maintenance")
        expect(source).to_contain_text("Processed library")
        page.get_by_role("button", name="History", exact=True).click()
        dialog.get_by_role("button", name="Delete Trail access").click()
        page.get_by_role("dialog", name="Delete this conversation?").get_by_role("button", name="Remove").click()
        expect(dialog).to_contain_text("No saved history yet.")
        dialog.get_by_role("button", name="Close", exact=True).click()
        expect(page.get_by_role("button", name="Recent questions", exact=True)).to_have_count(0)
        expect(page.get_by_role("log", name="Conversation")).not_to_contain_text("Trail access")
        assert page.request.get("/api/work-history/search").json()["total"] == 2


def test_question_history_beyond_live_conversation(isolated_library):
    with dashboard_page(isolated_library, "long-question-history") as page:
        model = dict(alias="demo", model="reader", host="localhost", name="Demo", fingerprint="test", remote=False)
        page.route("**/api/document-qa/models", lambda route: route.fulfill(json={"models": [model]}))
        page.route("**/api/document-qa", lambda route: route.fulfill(json={
            "answer": "One more answer.", "model": "reader", "panels": [],
        }))
        page.goto("/tools/ask?library=all")
        page.evaluate("""() => localStorage.setItem("document-qa:v1:{}:test", JSON.stringify(Array.from(
            {length: 12}, (_, i) => ({question:"Question " + i, answer:"Answer " + i, panels:[], model:"reader"}))))""")
        page.reload()
        question = page.get_by_role("textbox", name="Ask a question")
        question.fill("Thirteenth")
        question.press("Enter")
        expect(page.get_by_text("One more answer.", exact=True)).to_be_visible()
        expect(page.get_by_text("Answer 0", exact=True)).to_have_count(0)
        page.reload()
        history = page.get_by_role("button", name="History", exact=True)
        history.click()
        dialog = page.get_by_role("dialog", name="Document Q&A history")
        dialog.get_by_role("textbox").fill("Question 0")
        dialog.get_by_role("button", name=re.compile("^Question 0")).click()
        expect(page.get_by_text("Answer 0", exact=True)).to_be_visible()
        page.get_by_role("button", name="Back to conversation").click()
        history.click()
        dialog.get_by_role("button", name="Remove Thirteenth").click()
        confirm = page.get_by_role("dialog", name="Remove this question and answer?")
        confirm.get_by_role("button", name="Remove").click()
        expect(dialog.get_by_text("Thirteenth")).to_have_count(0)
        dialog.get_by_role("button", name="Close").click()
        expect(page.get_by_text("One more answer.", exact=True)).to_have_count(0)
        clear = page.get_by_role("button", name="Clear conversation")
        clear.click()
        page.get_by_role("dialog").get_by_role("button", name="Cancel").click()
        expect(page.get_by_text("Answer 1", exact=True)).to_be_attached()
        clear.click()
        page.get_by_role("dialog").get_by_role("button", name="Clear conversation").click()
        expect(page.get_by_role("dialog", name="Clear this conversation?")).to_have_count(0)
        expect(clear).to_be_disabled()
        page.reload()
        history.click()
        expect(dialog).to_contain_text("No recent activity")


def test_all_wiki_runs_and_old_browser_links_are_reachable(isolated_library):
    with dashboard_page(isolated_library, "tool-pages") as page:
        def runs(route):
            offset = int(parse_qs(urlsplit(route.request.url).query)["offset"][0])
            route.fulfill(json={"more": offset == 0, "items": [{
                "id": f"wiki-run-{i}", "title": f"Article {i}", "method": "test.wiki",
                "scope": {"scope_type": "root"}, "updated": "2026-01-01T00:00:00Z", "status": "done",
            } for i in range(offset, min(41, offset + 40))]})

        page.route("**/api/work-history/runs/wiki?*", runs)
        page.goto("/tools/wikis")
        page.get_by_role("button", name="History", exact=True).click()
        history = page.get_by_role("dialog", name="Wikis history")
        expect(history.get_by_text("Article 0", exact=True)).to_be_visible()
        expect(history.get_by_text("Article 1", exact=True)).to_be_visible()
        history.get_by_role("textbox").fill("Article 40")
        expect(history.get_by_text("Article 40", exact=True)).to_be_visible()
        expect(history.get_by_role("link", name="Run", exact=True)).to_have_attribute("href", "/intake/runs/wiki-run-40")
        expect(history.get_by_role("button", name="Remove Article 40")).to_have_count(0)

        page.goto("/files")
        page.get_by_role("button", name="Recent files", exact=True).click()
        recent = page.get_by_role("dialog", name="Recent files")
        expect(recent).to_contain_text("No recent files")
        page.evaluate("""async () => {
          const request = indexedDB.open("osii-browser-history");
          const db = await new Promise(resolve => { request.onsuccess = () => resolve(request.result); });
          const tx = db.transaction("records", "readwrite");
          for (let i = 0; i < 48; i++) {
            const id = "/files/fixture-" + i;
            tx.objectStore("records").put({ library:"default", tool:"files", id, to:id,
              title:"Sample " + i, updated:new Date(2026, 0, 1, 0, i).toISOString() });
          }
          await new Promise(resolve => { tx.oncomplete = resolve; });
          db.close();
        }""")
        page.reload()
        page.get_by_role("button", name="Recent files", exact=True).click()
        recent.get_by_role("textbox").fill("Sample 0")
        recent.get_by_role("button", name="Remove Sample 0").click()
        confirm = page.get_by_role("dialog", name="Remove this link from history?")
        confirm.get_by_role("button", name="Remove").click()
        expect(recent.get_by_text("No matches.")).to_be_visible()
