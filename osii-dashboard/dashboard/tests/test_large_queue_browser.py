"""Opt-in production browser exercise using the SQLite crash-test corpus."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

import pytest
from playwright.sync_api import expect

from test_local_browser import DASHBOARD, dashboard_page, isolated_library, running_process


@pytest.mark.skipif(os.getenv("OSII_TEST_LARGE_QUEUE") != "1", reason="Opt in to the 500,000-file queue exercise")
def test_large_queue_and_retry(isolated_library):
    root, _, env = isolated_library
    source = root / "documents"
    env["SHARED_VOLUME_ROOT"] = str(source)
    db = root / ".osii" / "state" / "jobs.sqlite3"
    subprocess.run([
        sys.executable, "-c",
        "from benchmark_run_store import seed,worker; from pathlib import Path; import os; "
        "root=Path(os.environ['OSII_ROOT']); seed(root,500000,1001); worker(root,'prepare',0)",
    ], cwd=DASHBOARD.parents[1] / "osii-core" / "tests", env=env, check=True, timeout=300)
    with closing(sqlite3.connect(db)) as conn:
        conn.executescript("""
            CREATE TRIGGER keep_done BEFORE UPDATE ON run_items WHEN OLD.status='done'
            BEGIN SELECT RAISE(ABORT,'Repeated a completed file'); END;
            CREATE TRIGGER keep_files BEFORE DELETE ON run_items
            BEGIN SELECT RAISE(ABORT,'Removed a file'); END;
        """)

    def settled(failures):
        with closing(sqlite3.connect(db)) as conn:
            start = time.monotonic()
            while conn.execute("SELECT status FROM queue_jobs").fetchone()[0] != "done":
                assert time.monotonic() - start < 30
                time.sleep(0.1)
            assert conn.execute("SELECT count(*) FROM run_items WHERE status='done'").fetchone()[0] == 500000 - failures
            last = conn.execute("SELECT data_json FROM run_items WHERE ordinal=499999").fetchone()
            assert len(json.loads(last[0])["diagnostics"]) == 2

    library = root, source, env
    with running_process([sys.executable, "-m", "osii.worker"], cwd=root, env=env), dashboard_page(library, "queue-scale") as page:
        page.set_viewport_size({"width": 1280, "height": 760})
        requests = []
        page.on("request", lambda req: requests.append(req.url))
        grid = page.get_by_role("table", name="Processing queue")
        files = page.get_by_role("table", name="Files and processors")

        def button(scope, name):
            return scope.get_by_role("button", name=name, exact=True)

        def first(table, name):
            expect(table.locator("tbody tr").first).to_contain_text(name, timeout=15000)

        def jump(name, number):
            field = page.get_by_role("textbox", name=name, exact=True)
            field.fill(str(number))
            field.press("Enter")

        def retry(label):
            with page.expect_response(lambda res: res.url.endswith("/retry-reading") and res.request.method == "POST") as post:
                button(page, label).click()
            assert post.value.ok

        page.goto("/queue")
        expect(grid.locator("tbody tr")).to_have_count(50, timeout=15000)
        def scroll_to_more(table, offset):
            table.evaluate("t => t.parentElement.scrollTop = t.parentElement.scrollHeight")
            expect(table.locator(f'tbody tr[data-page="{offset}"]').first).to_be_visible(timeout=15000)

        for offset in (50, 100, 150, 200):
            scroll_to_more(grid, offset)
        expect(grid.locator("tbody tr")).to_have_count(150)
        grid.evaluate("t => t.parentElement.scrollTop = 0")
        expect(grid.locator('tbody tr[data-page="50"]').first).to_be_visible(timeout=15000)
        button(grid, "Disposition").click()
        first(grid, "499999.txt")
        button(grid, "File or scope").click()
        first(grid, "0.txt")
        jump("Queue page", 10000)
        first(grid, "99954.txt")
        button(grid, "File or scope").click()
        first(grid, "99999.txt")
        search = page.get_by_role("textbox", name="Find in queue")
        search.fill("499999.TXT")
        expect(grid.locator("tbody tr")).to_have_count(1)
        first(grid, "499999.txt")
        search.fill("")
        expect(grid.locator("tbody tr")).to_have_count(50)
        button(page, "1 issue").click()
        expect(grid.locator("tbody tr")).to_have_count(1)
        button(grid, "Actions for 499999.txt").click()
        retry("Retry reading in run")
        settled(1)
        expect(button(grid, "Actions for 499999.txt")).to_be_enabled(timeout=15000)
        button(grid, "Actions for 499999.txt").click()
        page.get_by_role("link", name="Run & diagnostics").click()
        first(files, "0.txt")
        expect(page.get_by_role("region", name="Failures")).to_contain_text("499999.txt")
        scroll_to_more(files, 25)
        expect(files.locator("tbody tr")).to_have_count(50)
        button(page, "Next files").click()
        first(files, "25.txt")
        jump("Files page", 20000)
        first(files, "499975.txt")
        button(files, "File").click()
        first(files, "0.txt")
        button(files, "File").click()
        first(files, "99999.txt")
        button(files, "Status").click()
        first(files, "499999.txt")
        issues = page.get_by_role("checkbox", name="Issues only")
        issues.check()
        expect(files.locator("tbody tr")).to_have_count(1)
        issues.uncheck()
        expect(files.locator("tbody tr")).to_have_count(25)
        page.get_by_role("textbox", name="Find a file or path").fill("345678.txt")
        expect(files.locator("tbody tr")).to_have_count(1)
        first(files, "345678.txt")
        assert not any("/logs" in url for url in requests)
        log = page.locator("details").filter(has_text="Run log")
        page.get_by_text("Run log", exact=True).click()
        expect(log).to_contain_text("499999.txt")
        button(log, "Older").click()
        expect(log).not_to_contain_text("499999.txt")
        page.get_by_text("Run log", exact=True).click()
        (source / "499999.txt").write_text("The repaired file.", encoding="utf8")
        retry("Retry reading")
        settled(0)
        expect(page.get_by_role("region", name="Failures")).to_have_count(0, timeout=15000)
        expect(button(page, "Retry reading")).to_have_count(0)
        page.reload()
        expect(files.locator("tbody tr")).to_have_count(25)
        expect(page.get_by_role("region", name="Failures")).to_have_count(0)
        page.get_by_role("link", name="Back to queue").click()
        expect(page.get_by_text("No work matches these filters.")).to_be_visible()
        assert "disposition=failed" in page.url
        button(page, "Reset filters and sort").click()
        search.fill("499999.txt")
        expect(grid.locator("tbody tr")).to_have_count(1)
        expect(grid.locator("tbody tr")).to_contain_text("Completed")
        expect(button(page, "1 issue")).to_have_count(0)
        assert not any(url.endswith("/api/runs/large") for url in requests)
