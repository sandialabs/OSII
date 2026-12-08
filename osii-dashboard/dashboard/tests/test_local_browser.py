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
            command = [sys.executable, "-m", "uvicorn", "app.main:app", "--app-dir", str(services / name), "--port", str(port)]
            stack.enter_context(running_server(command, url=endpoint + "/health", cwd=root, env=env))
            endpoints.append(endpoint)
        env.update(OSII_PROCESSORS=",".join(endpoints), OSII_INTAKE_SYNTHESIZER="local.extractive-preview",
                   OSII_DEFAULT_EMBEDDER="local.hashing", EMBEDDING_MODEL="osii-local-hashing-v1")
        yield


@contextmanager
def dashboard_page(library, trace_name):
    root, _, env = library
    api_port = env["OSII_API_PORT"]
    core = [sys.executable, "-m", "uvicorn", "osii.main:app", "--port", str(api_port)]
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
        page.get_by_role("button", name="Split view", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("Original file unavailable")
        expect(page.get_by_role("alert")).to_contain_text(str(source.resolve()))
        expect(page.get_by_text("ubiquitous, convenient, on-demand network access", exact=False).first).to_be_visible()

        disconnected.rename(source)
        page.get_by_role("button", name="Retry", exact=True).click()
        expect(page.get_by_text("Page 1 of 7", exact=True)).to_be_visible()
        page.wait_for_function(
            "document.querySelector('canvas')?.getContext('2d')?.getImageData(0, 0, 1, 1).data[3] === 255",
        )
        page.get_by_role("button", name="Next", exact=True).click()
        expect(page.get_by_text("Page 2 of 7", exact=True)).to_be_visible()
        page.get_by_role("button", name="Document metadata", exact=True).click()
        expect(page.get_by_role("separator", name="Resize document panes")).to_be_visible()
        expect(page.get_by_text("Page 1 of 7", exact=True)).to_be_visible()
        expect(page.get_by_role("main").get_by_role("link", name="Open OCR Workbench")).to_have_count(0)
        page.get_by_role("button", name="Single view", exact=True).click()
        expect(page.get_by_role("separator", name="Resize document panes")).to_have_count(0)
        page.get_by_role("button", name="File details", exact=True).click()
        expect(page.get_by_text(str(source.resolve()), exact=True)).to_be_visible()
        expect(page.get_by_text("File type", exact=True)).to_be_visible()
        page.get_by_role("button", name=re.compile("Collection membership")).click()
        expect(page.get_by_text("This file is part of no collections.", exact=True)).to_be_visible()
        page.get_by_role("button", name="Original file", exact=True).click()
        expect(page.get_by_text("Page 1 of 7", exact=True)).to_be_visible()
        page.get_by_role("button", name="Next", exact=True).click()
        expect(page.get_by_text("Page 2 of 7", exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name="Original file", exact=True)).to_be_visible()
        expect(page.get_by_role("separator", name="Resize document panes")).to_have_count(0)


def queue_directory(page, path, names, status, *, last_folder=None):
    page.goto("/intake/advanced")
    flow = page.get_by_role("combobox", name="Processing flow")
    flow.click()
    page.get_by_role("option", name="Intermediate", exact=True).click()
    clear = page.get_by_role("button", name="Clear selection", exact=True)
    browse = page.get_by_role("button", name="Browse files")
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
            browse.click()
    else:
        browse.click()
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
        page.goto("/browse")
        page.get_by_role("button", name="Open folder osii_files", exact=True).click()
        expect(page.get_by_role("button", name="Open file welcome.txt", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Open file inspection.txt", exact=True)).to_have_count(0)
        page.get_by_role("button", name="Open folder reports", exact=True).click()
        expect(page.get_by_role("button", name="Open file inspection.txt", exact=True)).to_be_visible()

        page.goto("/browse?folder_id=older-reports")
        expect(page.get_by_role("button", name="Open file inspection.txt", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Open file welcome.txt", exact=True)).to_have_count(0)


def test_intake_from_two_locations_is_browsable_even_after_source_goes_offline(isolated_library):
    root, source, env = isolated_library
    first = source / "reports"
    second = root / "another-location" / "reports"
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
        expect(page.get_by_role("heading", name="Browse")).to_be_visible()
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
        page.get_by_role("button", name="Open folder Other locations").click()
        for name in second.as_posix().lstrip("/").split("/"):
            page.get_by_role("button", name="Open folder " + name, exact=True).click()
        expect(page.get_by_role("button", name="Open file damaged.pdf")).to_have_count(0)
        page.get_by_role("button", name="Open file report.txt").click()
        expect(page).to_have_url(re.compile("/files/" + second_id))
        expect(page.get_by_role("heading", name="Original file", exact=True)).to_be_visible()
        page.get_by_role("button", name="local.native-text Primary", exact=True).click()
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

        folder = "external/" + second.as_posix().lstrip("/")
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

        (root / "offline").rename(second.parent)
        shutil.copyfile(SAMPLE, second / "damaged.pdf")
        page.goto("/queue")
        failed_row.get_by_role("button", name="Actions for damaged.pdf").click()
        page.get_by_role("menuitem", name="Retry reading in run").click()
        expect(page.get_by_role("alert").filter(has_text="Retry queued.")).to_be_visible()
        failed_row.get_by_role("link", name="damaged.pdf").click()
        expect(page.get_by_text("Completed", exact=True).first).to_be_visible(timeout=30_000)
        expect(failures).to_have_count(0, timeout=30_000)
        after_retry = page.request.get("/api/runs/" + second_run["id"]).json()
        good_item = next(item for item in second_run["items"] if item["status"] == "done")
        kept = next(item for item in after_retry["items"] if item["file_id"] == good_item["file_id"])
        assert kept["finished_at"] == good_item["finished_at"]
        assert kept["extraction_variant_id"] == good_item["extraction_variant_id"]
        page.get_by_role("link", name="Back to queue").click()
        good_row = grid.get_by_role("row", name=re.compile("report.txt")).filter(
            has=page.locator(f'a[href="{detail_path}"]')
        )
        good_row.get_by_role("checkbox", name="Select report.txt").check()
        page.get_by_role("button", name="Requeue 1 file").click()
        dialog = page.get_by_role("dialog", name="Requeue 1 file")
        with page.expect_response(lambda response: response.url.endswith("/api/runs")
                                  and response.request.method == "POST") as repeated:
            dialog.get_by_role("button", name="Queue files").click()
        assert repeated.value.ok, repeated.value.text()
        requeued = repeated.value.json()
        assert requeued["id"] != second_run["id"] and requeued["resolved_count"] == 1
        saved = page.request.get(f"/api/runs/{requeued['id']}").json()
        assert saved["selection"]["paths"] == [str(second / "report.txt")]


def test_processor_settings_are_saved_on_a_dedicated_page(isolated_library):
    _, _, env = isolated_library
    with baseline_processors(isolated_library), dashboard_page(isolated_library, "processor-details") as page:
        page.goto("/intake/advanced")
        expect(page.get_by_role("combobox", name="Processing flow")).to_be_visible()
        expect(page.get_by_role("spinbutton", name="chunk chars")).to_have_count(0)
        page.get_by_role("link", name="Edit selected flow").click()
        expect(page.get_by_role("heading", name="Basic", exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name="Flowchart")).to_be_visible()
        expect(page.get_by_role("textbox", name="Allowed file types")).to_have_value(re.compile(r"\.pdf"))
        description = page.get_by_role("textbox", name="Description", exact=True)
        description.fill("Read native text from selected documents.")
        page.get_by_role("button", name="Save flow", exact=True).click()
        expect(page.get_by_role("button", name="Save flow", exact=True)).to_be_disabled()
        page.reload()
        expect(description).to_have_value("Read native text from selected documents.")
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
        expect(breadcrumbs.get_by_role("link", name="Setup", exact=True)).to_have_attribute("href", "/admin/processors")
        page.get_by_role("link", name="Back to flow").click()
        expect(page.get_by_role("heading", name="Basic", exact=True)).to_be_visible()
        page.get_by_role("link", name="Back to intake").click()
        expect(page).to_have_url(re.compile(r"/intake/advanced$"))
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
        for route, label in [
            ("/search", "Search"),
            ("/chat", "Chat"),
            ("/research", "Create a Report"),
            ("/library-overview", "Analyze Library"),
            ("/tools/collections", "Create Collections"),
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

        breadcrumbs.get_by_role("link", name="Toolbox").click()
        expect(page).to_have_url(re.compile(r"/tools$"))
        expect(page.get_by_role("navigation", name="Breadcrumbs")).to_have_count(0)
        navigation = page.get_by_role("navigation", name="Main navigation")
        expect(navigation.get_by_text("Menu", exact=True)).to_have_count(0)
        expect(page.get_by_text("Library-wide processing", exact=True)).to_have_count(0)
        expect(page.get_by_role("link", name=re.compile("^Wikis "))).to_have_attribute("href", "/tools/wikis")
        expect(navigation.get_by_text("Create a wiki", exact=True)).to_have_count(0)
        expect(page.get_by_role("link", name="Search index", exact=True)).to_have_attribute("href", "/tools/search-index")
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
        page.get_by_role("button", name="Recent searches", exact=True).click()
        history = page.get_by_role("dialog", name="Recent searches")
        expect(history.get_by_role("button", name=re.compile(r"^inspection"))).to_be_visible()
        history.get_by_role("button", name="Close", exact=True).click()
        page.get_by_role("button", name="Search options", exact=True).click()
        expect(page.get_by_role("dialog", name="Search options").get_by_role("combobox", name=re.compile("Search mode"))).to_be_visible()
        page.get_by_role("dialog", name="Search options").get_by_role("button", name="Close", exact=True).click()
        expect(page.get_by_role("button", name="Open Match", exact=True).first).to_be_in_viewport()
        page.set_viewport_size({"width": 1380, "height": 900})
        file.rename(root / "offline-inspection.txt")
        page.goto("/admin/processors?view=advanced")
        page.get_by_role("button", name=re.compile(r"^6\. Build index")).click()
        expect(page).to_have_url(re.compile(r"/tools/search-index$"))
        expect(page.get_by_role("heading", name="Search index", exact=True)).to_be_visible()
        expect(page.get_by_text("Connect a working semantic embedding model.", exact=True)).to_be_visible()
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
        page.get_by_role("menuitem", name="Queue another action").click()
        dialog = page.get_by_role("dialog", name="Queue action")
        dialog.get_by_role("combobox", name="Processing action").click()
        page.get_by_role("option", name="Build embeddings", exact=True).click()
        with page.expect_response(lambda response: response.url.endswith("/api/embeddings/build")
                                  and response.request.method == "POST") as selected:
            dialog.get_by_role("button", name="Queue processing").click()
        assert selected.value.ok, selected.value.text()
        assert selected.value.request.post_data_json["file_ids"] == run["indexing_file_ids"]
        selected_row = page.get_by_role("table", name="Processing queue").get_by_role("row", name=re.compile("Embed selected files"))
        expect(selected_row.get_by_text("Completed", exact=True)).to_be_visible(timeout=30_000)

        page.goto("/tools")
        page.get_by_role("link", name="Stats Keywords Enricher", exact=True).click()
        expect(page.get_by_role("heading", name="Stats Keywords Enricher", exact=True)).to_be_visible()
        page.get_by_role("combobox", name="Scope", exact=False).click()
        page.get_by_role("option", name="Library", exact=True).click()
        with page.expect_response(lambda response: response.url.endswith("/api/enrichment-jobs/run")
                                  and response.request.method == "POST") as tool:
            page.get_by_role("button", name="Run", exact=True).click()
        assert tool.value.ok, tool.value.text()
        page.get_by_role("link", name="View run", exact=True).click()
        expect(page.get_by_role("region", name="Processors and models")).to_contain_text("stats_keywords")
        expect(page.get_by_role("table", name="Files and processors")).to_contain_text(file.name)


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
        description="Test processor", kind=ProcessorKind.ENRICHER,
        capabilities=Capability(scope_types=["collection"], output_kinds=["wiki_markdown"], batch_reduction="wiki"),
    )

    def enrich(self, request):
        document = request.scope.documents[0]
        data = WikiMarkdownArtifactData(title="Inspection wiki",
            markdown="## Inspection guidance\\n\\n" + document.text,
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
        page.get_by_role("combobox", name="Choose a document", exact=True).fill(file.name)
        page.get_by_role("option", name=file.name, exact=True).click()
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
        page.get_by_role("link", name=re.compile("^Wikis ")).click()
        page.get_by_role("link", name="Create a wiki", exact=True).click()
        page.get_by_role("combobox", name="Choose a collection", exact=True).fill("Inspection team")
        page.get_by_role("option", name="Inspection team", exact=True).click()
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
        page.reload()
        expect(page.get_by_role("article").get_by_role("heading", name="Inspection guidance")).to_be_visible()
        page.get_by_text("Source documents (1)", exact=True).click()
        expect(page.get_by_role("link", name=file.name, exact=True)).to_have_attribute("href", f"/files/{file_id}")
        page.get_by_role("tab", name="Edit", exact=True).click()
        expect(page.get_by_role("textbox", name="Wiki Markdown")).to_be_visible()
        page.get_by_role("link", name="Recent wikis", exact=True).click()
        page.get_by_role("link", name="Inspection team", exact=False).click()
        expect(page.get_by_role("article").get_by_role("heading", name="Inspection guidance")).to_be_visible()


def test_simple_intake_connects_models_before_document_selection(isolated_library):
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
from app import main
app = main.app

if shutil.which("tesseract") is None:
    def ocr_fixture(*args, **kwargs):
        return {{"text": "Inspection records", "regions": [], "page_width": 600, "page_height": 175}}
    main._ocr_page = ocr_fixture
""")
    command = [sys.executable, "-m", "uvicorn", "app.main:app", "--app-dir", str(services / "model-provider-bridge"), "--port", str(bridge_port)]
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
        expect(page.get_by_role("heading", name="1. Connect models", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Browse files", exact=True)).to_have_count(0)
        blocked = page.request.post("/api/runs", data={"processing_flow_id": "quick-start", "queue_paths": [str(text)]})
        assert blocked.status == 409, blocked.text()

        page.get_by_role("button", name="Advanced", exact=True).click()
        page.get_by_role("menuitem", name="Advanced intake", exact=True).click()
        page.get_by_role("button", name="Browse files", exact=True).click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_role("list", name="Locations", exact=True)).to_be_visible()
        expect(dialog.get_by_role("navigation", name="Folder breadcrumbs")).to_have_count(0)
        dialog.get_by_role("textbox", name="Folder path", exact=True).fill(str(source))
        dialog.get_by_role("button", name="Go", exact=True).click()
        expect(dialog.get_by_role("list", name="Locations", exact=True)).to_have_count(0)
        expect(dialog.get_by_role("button", name="Parent folder", exact=True)).to_be_enabled()
        dialog.get_by_text(text.name, exact=True).click()
        dialog.get_by_text(damaged.name, exact=True).click()
        dialog.get_by_text(unknown.name, exact=True).click()
        dialog.get_by_text(image.name, exact=True).click()
        dialog.get_by_text(scan.name, exact=True).click()
        dialog.get_by_role("button", name="Use 5 files", exact=True).click()
        page.get_by_role("navigation", name="Breadcrumbs").get_by_role("link", name="Intake & Setup").click()

        page.get_by_role("button", name="Connect embedding model", exact=True).click()
        connect = page.get_by_role("dialog", name="Connect embedding model")
        connect.get_by_role("textbox", name="Endpoint URL").fill(endpoint)
        connect.get_by_label("API key").fill("fixture-key-original")
        connect.get_by_role("button", name="Find models", exact=True).click()
        connect.get_by_role("combobox", name="Embedding model", exact=True).click()
        page.get_by_role("option", name="fixture-vectors", exact=True).click()
        connect.get_by_role("button", name="Save and test", exact=True).click()
        expect(connect).to_have_count(0)
        expect(page.get_by_role("button", name="Browse files", exact=True)).to_have_count(0)

        page.get_by_role("button", name="Connect language model", exact=True).click()
        connect = page.get_by_role("dialog", name="Connect language model")
        connect.get_by_role("combobox", name="Connection", exact=True).click()
        page.get_by_role("option", name=endpoint).click()
        connect.get_by_role("button", name="Find models", exact=True).click()
        connect.get_by_role("combobox", name="Language model", exact=True).click()
        page.get_by_role("option", name="fixture-broken", exact=True).click()
        connect.get_by_role("button", name="Save and test", exact=True).click()
        expect(connect.get_by_role("alert")).to_contain_text("400")
        expect(page.get_by_role("button", name="Browse files", exact=True)).to_have_count(0)
        connect.get_by_role("combobox", name="Language model").click()
        page.get_by_role("option", name="fixture-writing", exact=True).click()
        connect.get_by_role("button", name="Save and test", exact=True).click()
        expect(connect).to_have_count(0)

        process = page.get_by_role("button", name="Process 5 files", exact=True)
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
        text_version = page.get_by_role("button", name="local.tesseract-page-ocr Primary", exact=True)
        text_version.click()
        expect(page.get_by_role("button", name="Current text", exact=True)).to_have_count(0)
        expect(page.get_by_role("button", name="Edit Text", exact=True)).to_have_count(0)
        expect(page.get_by_text("Inspection records", exact=True)).to_be_visible()
        page.get_by_role("button", name="Keywords", exact=True).click()
        expect(page.get_by_role("list", name="Keywords", exact=True)).to_contain_text("inspection")
        expect(page.get_by_role("table", name="Document statistics and keywords")).to_have_count(0)

        page.goto("/tools/ocr?file_id=" + scanned_id)
        page.get_by_role("button", name="Edit Text", exact=True).click()
        page.get_by_role("textbox", name="Edit segment text", exact=True).fill("Corrected inspection records")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.get_by_role("button", name="Edit Text", exact=True)).to_be_visible()
        page.goto("/files/" + scanned_id)
        text_version.click()
        expect(page.get_by_text("Corrected inspection records", exact=True)).to_be_visible()

        secret = root / "secrets.env"
        secret.write_text(secret.read_text().replace("fixture-key-original", "fixture-key-replaced"))
        page.goto("/intake")
        expect(page.get_by_role("button", name="Browse files", exact=True)).to_have_count(0)
        assert not page.request.get("/api/intake/quick-start").json()["ready"]
