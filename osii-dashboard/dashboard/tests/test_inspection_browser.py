"""Use the sidebar and inspect a real worker trial, without a model or network drive."""

from pathlib import Path
import sys

from playwright.sync_api import expect

from osii.domain.catalog_db import rebuild_catalog
from osii.extraction.native_text_extractor import NativeTextExtractor
from test_local_browser import dashboard_page, isolated_library, running_process


def test_inspection_from_sidebar_to_trial_and_lineage(isolated_library):
    base, source, env = isolated_library
    root = Path(env["OSII_ROOT"])
    for i in range(8):
        path = source / (f"note-{i}.txt" if i < 7 else "excluded.txt")
        path.write_text(f"Entry {i}. Birds live in forests. Forests provide shelter.")
        NativeTextExtractor().extract(source_path=path, data_volume_root=source.parent, osii_store=root)
    rebuild_catalog(root)
    with (running_process([sys.executable, "-m", "osii.worker"], cwd=base, env=env),
          dashboard_page(isolated_library, "inspection") as page):
        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        page.goto("/files")
        button("Data Viewer").click()
        expect(page.get_by_role("tab", name="Documents")).to_have_attribute("aria-selected", "true")
        expect(page.get_by_text("8 documents", exact=True)).to_be_visible()
        expect(page.get_by_role("columnheader", name="Revisions")).to_have_count(0)
        button("Technical details").click()
        expect(page.get_by_role("columnheader", name="Revisions")).to_be_visible()
        button("Simple view").click()
        button("Filters").click()
        expect(page.get_by_role("combobox", name="Processor or model")).to_be_visible()
        button("Filters").click()
        page.get_by_role("searchbox", name="Find a file").fill("note-")
        no_summary = page.get_by_role("button", name="No summary 7")
        no_summary.click()
        expect(no_summary).to_have_attribute("aria-pressed", "true")
        button("Select all 7 matching").click()
        button("note-0.txt").click()
        expect(page.get_by_role("region", name="Current results")).to_contain_text("Not indexed")
        expect(page.get_by_role("table", name="Text versions")).to_have_count(0)
        button("Try another reader").click()
        readers = page.get_by_role("dialog", name="Processing options")
        expect(readers.get_by_text("Requires originals")).to_be_visible()
        expect(readers.get_by_text("Use saved text")).to_have_count(0)
        button("Close processing options").click()
        button("Index text").click()
        expect(page.get_by_role("dialog", name="Index saved text?")).to_contain_text("1 selected file")
        button("Cancel").click()
        button("Processing history & technical details").click()
        expect(page.get_by_role("table", name="Text versions")).to_contain_text("Primary")
        button("Documents").click()
        expect(page.get_by_text("7 selected")).to_be_visible()
        button("Processing options").click()
        panel = page.get_by_role("dialog", name="Processing options")
        panel.get_by_text("Keyword frequencies", exact=True).click()
        button("Review files").click()
        expect(panel.get_by_text("7 files selected")).to_be_visible()
        button("Try 5 first").click()
        button("Queue 5 files").click()
        expect(panel.get_by_text("Trial · done · 5 / 5")).to_be_visible(timeout=20000)
        button("Close processing options").click()
        button("Refresh inspection").click()
        expect(page.get_by_text("7 selected")).to_have_count(0)
        button("note-3.txt").click()
        expect(button("Compare results")).to_be_visible()
        button("Processing history & technical details").click()
        products = page.get_by_role("table", name="Product revisions")
        expect(products).to_contain_text("stats_keywords")
        expect(products.get_by_role("link", name="Run")).to_be_visible()
        button("Processing history & technical details").click()
        button("Compare results").click()
        expect(button("Queue remaining 2")).to_be_visible()
        expect(panel.get_by_role("combobox", name="Compare results")).to_contain_text("note-3.txt")
        button("Close processing options").click()
        page.get_by_role("tab", name="SQL").click()
        button("Coverage").click()
        button("Run SELECT").click()
        expect(page.get_by_role("table", name="Query results")).to_contain_text("8")
        assert len(list(root.glob("objects/*/enrichments/keywords--stats_keywords.json"))) == 5
