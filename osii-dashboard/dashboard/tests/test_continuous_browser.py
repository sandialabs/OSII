"""Exercise scrolling with real original files and a disposable local library."""

from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED

import pymupdf
from playwright.sync_api import expect

from osii.extraction.common import init_doc_context, record_source_metadata
from test_local_browser import dashboard_page, isolated_library


def register(library, path):
    _, source, env = library
    ctx = init_doc_context(path, source.parent)
    record_source_metadata(Path(env["OSII_ROOT"]), ctx, "Browser fixture")
    return "/files/" + ctx["file_id"]


def bottom(element):
    element.evaluate("node => node.scrollTop = node.scrollHeight")


def test_continuous_originals(isolated_library):
    _, source, _ = isolated_library
    pdf = source / "book.pdf"
    with pymupdf.open() as book:
        for i in range(35):
            book.new_page(width=612, height=792 if i % 2 else 640).insert_text((20, 60), f"Page {i+1}")
        book.save(pdf)
        image = book[0].get_pixmap().tobytes("png")
    word = source / "notes.docx"
    with ZipFile(word, "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", '<w:document xmlns:w="urn:word"><w:body>'
            '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Reference table</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
            + "".join(f"<w:p><w:r><w:t>Paragraph {i}</w:t></w:r></w:p>" for i in range(400))
            + "</w:body></w:document>")
    slides = source / "talk.pptx"
    with ZipFile(slides, "w", ZIP_DEFLATED) as archive:
        archive.writestr("ppt/presentation.xml", '<p:presentation xmlns:p="urn:slides" xmlns:r="urn:rels">'
            + "".join(f'<p:sldId id="{i}" r:id="slide{i}"/>' for i in range(12, 0, -1)) + "</p:presentation>")
        archive.writestr("ppt/_rels/presentation.xml.rels", "<Relationships>"
            + "".join(f'<Relationship Id="slide{i}" Target="slides/slide{i}.xml"/>' for i in range(1, 13)) + "</Relationships>")
        for i in range(1, 13):
            archive.writestr(f"ppt/slides/slide{i}.xml", '<p:sld xmlns:p="urn:slides" xmlns:a="urn:drawing" xmlns:r="urn:rels">'
                f'<p:spTree><p:sp><a:p><a:r><a:t>Topic {i}</a:t></a:r></a:p></p:sp><p:pic><a:blip r:embed="img"/></p:pic></p:spTree></p:sld>')
        archive.writestr("ppt/slides/_rels/slide12.xml.rels", '<Relationships><Relationship Id="img" Target="../media/preview.png"/></Relationships>')
        archive.writestr("ppt/media/preview.png", image)
    csv = source / "results.csv"
    csv.write_text('Name,Notes\r\n"Zürich, CH","First line\nsecond ""line"""\r\n' +
                   "".join(f'Row {i},Example data for the preview\r\n' for i in range(1, 1800)), encoding="utf-8-sig")

    with dashboard_page(isolated_library, "continuous-originals") as page:
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(register(isolated_library, pdf) + "?page=17")
        reader = page.get_by_role("region", name="PDF pages")
        expect(page.get_by_text("Page 17 of 35")).to_be_visible()
        reader.hover()
        page.mouse.wheel(0, 1100)
        expect(page.get_by_text("Page 18 of 35")).to_be_visible()
        assert reader.locator("canvas").count() < 6
        page.get_by_text("Page 18 of 35").click()
        page.get_by_label("Go to page").fill("33")
        page.get_by_label("Go to page").press("Enter")
        expect(page.get_by_text("Page 33 of 35")).to_be_visible()

        page.goto(register(isolated_library, word))
        reader = page.get_by_role("region", name="Word document")
        expect(reader.get_by_text("Reference table")).to_be_visible()
        expect(reader.get_by_text("Paragraph 399")).to_have_count(0)
        bottom(reader)
        expect(reader.get_by_text("Paragraph 399")).to_be_visible()
        page.goto(register(isolated_library, slides))
        reader = page.get_by_role("region", name="Presentation slides")
        expect(reader.get_by_role("group", name="Slide 1", exact=True)).to_contain_text("Topic 12")
        expect(reader.get_by_role("img")).to_be_visible()
        bottom(reader)
        expect(reader.get_by_role("group", name="Slide 12", exact=True)).to_contain_text("Topic 1")

        page.goto(register(isolated_library, csv))
        table = page.get_by_role("table", name="Spreadsheet")
        expect(table.get_by_text("Zürich, CH")).to_be_visible()
        expect(table.get_by_text('First line second "line"')).to_be_visible()
        expect(page.get_by_text("199 rows loaded")).to_be_visible()
        bottom(table)
        expect(page.get_by_text("399 rows loaded")).to_be_visible()
        assert table.get_by_role("row").count() < 55
        page.get_by_label("Filter loaded rows").fill("Row 328")
        expect(table.get_by_text("Row 328", exact=True)).to_be_visible()
        page.get_by_label("Filter loaded rows").fill("Row 1799")
        page.get_by_role("button", name="Search remaining rows").click()
        expect(table.get_by_text("Row 1799", exact=True)).to_be_visible()
        page.get_by_label("Filter rows").fill("")
        table.get_by_text("Name", exact=True).click()
        expect(table.get_by_role("cell").first).to_have_text("Row 1")
        assert not errors


def test_color_and_incremental_files(isolated_library):
    _, source, _ = isolated_library
    for index in range(102):
        path = source / f"sample-{index:03}.txt"
        path.write_text(str(index))
        register(isolated_library, path)
    with dashboard_page(isolated_library, "scroll-files") as page:
        page.goto("/files")
        files = page.get_by_role("button", name=re.compile("^Open file sample-"))
        expect(files).to_have_count(48)
        files.last.scroll_into_view_if_needed()
        expect(files).to_have_count(96)
        files.last.scroll_into_view_if_needed()
        expect(files).to_have_count(102)
        page.goto("/browse")
        expect(files).to_have_count(48)
        files.last.scroll_into_view_if_needed()
        expect(files).to_have_count(96)
        page.get_by_label("Filter this folder").fill("sample-100")
        expect(files).to_have_count(1)
        record = page.request.post("/api/collections", data={"name": "Field notes"}).json()["collection"]
        url = "/collections/" + record["id"]
        page.goto(url)

        def edit():
            page.get_by_role("button", name="Collection actions").click()
            page.get_by_role("menuitem", name="Edit collection").click()
            return page.get_by_role("dialog")

        dialog = edit()
        dialog.get_by_role("button", name="Green", exact=True).click()
        dialog.get_by_role("button", name="Save", exact=True).click()
        expect(dialog).to_have_count(0)
        page.reload()
        dialog = edit()
        expect(dialog.get_by_role("button", name="Green")).to_have_attribute("aria-pressed", "true")
        dialog.get_by_label("Custom color").fill("#abbccd")
        dialog.get_by_role("button", name="Save", exact=True).click()
        expect(dialog).to_have_count(0)
        assert page.request.get("/api" + url).json()["collection"]["color"].lower() == "#abbccd"


def test_return_to_file_lists(isolated_library):
    _, source, _ = isolated_library
    folder = source / "Issues"
    folder.mkdir()
    ids = []
    for index in range(103):
        path = folder / f"issue-{index:03}.txt"
        path.write_text(str(index))
        ids.append(register(isolated_library, path).split("/")[-1])
    extra = source / "index.txt"
    extra.write_text("Index")
    register(isolated_library, extra)

    with dashboard_page(isolated_library, "return-to-lists") as page:
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        crumbs = page.get_by_role("navigation", name="Breadcrumbs")
        files = page.get_by_role("button", name=re.compile("^Open file issue-"))
        target = page.get_by_role("button", name="Open file issue-032.txt", exact=True)
        query = page.get_by_role("textbox", name="Filter files")

        def descending(label="Sort files"):
            page.get_by_role("combobox", name=label).click()
            page.get_by_role("option", name="Name (Z–A)").click()
            expect(page.locator(".MuiMenu-root")).to_have_count(0)

        def open_deep_file():
            expect(files).to_have_count(48)
            files.last.scroll_into_view_if_needed()
            expect(files).to_have_count(96)
            expect(files.first).to_have_accessible_name("Open file issue-102.txt")
            target.evaluate("node => node.scrollIntoView({block: 'center'})")
            before = target.bounding_box()["y"]
            assert page.evaluate("scrollY") > 500
            target.click()
            expect(page.get_by_role("heading", name="issue-032.txt")).to_be_visible()
            return before

        def check_position(before):
            expect(files).to_have_count(96)
            expect(files.first).to_have_accessible_name("Open file issue-102.txt")
            expect(target).to_be_in_viewport()
            assert abs(target.bounding_box()["y"] - before) <= 1

        page.goto("/files")
        page.get_by_role("button", name="Search metadata").click()
        page.get_by_label("Filename or path", exact=True).fill("Issues")
        page.get_by_role("button", name="Show matching files").click()
        query.fill("issue-")
        descending()
        before = open_deep_file()
        page.go_back()
        expect(query).to_have_value("issue-")
        expect(page.get_by_role("button", name="Clear filters")).to_be_visible()
        check_position(before)
        target.click()
        crumbs.get_by_role("link", name="Files", exact=True).click()
        check_position(before)

        # Rebuild the expanded branch and page two with a completely cold cache.
        page.goto("/browse")
        page.get_by_role("button", name="Compact list").click()
        page.get_by_label("Filter this folder").fill("Issues")
        descending("Sort by")
        page.get_by_role("button", name="Expand Issues", exact=True).click()
        before = open_deep_file()
        page.go_back()
        check_position(before)
        target.click()
        expect(page.get_by_role("heading", name="issue-032.txt")).to_be_visible()
        page.reload()
        crumbs.get_by_role("link", name="Files", exact=True).click()
        expect(page.get_by_label("Filter this folder")).to_have_value("Issues")
        expect(page.get_by_role("button", name="Compact list")).to_have_attribute("aria-pressed", "true")
        expect(page.get_by_role("button", name="Collapse Issues", exact=True)).to_be_visible()
        check_position(before)

        record = page.request.post("/api/collections", data={"name": "Field notes"}).json()["collection"]
        url = "/collections/" + record["id"]
        assert page.request.post("/api" + url + "/members", data={"file_ids": ids}).ok
        page.goto("/collections")
        heading = page.get_by_role("heading", name="Collections", exact=True)
        expect(heading).to_be_visible()
        expect(heading.locator("xpath=ancestor::header")).to_have_css("background-color", "rgba(0, 0, 0, 0)")
        page.get_by_role("link", name=re.compile("Field notes")).click()
        query.fill("issue-")
        descending()
        page.get_by_role("button", name="List", exact=True).click()
        before = open_deep_file()
        crumbs.get_by_role("link", name="Field notes").click()
        expect(page.get_by_role("button", name="List", exact=True)).to_have_attribute("aria-pressed", "true")
        expect(query).to_have_value("issue-")
        check_position(before)
        target.click()
        expect(page.get_by_role("heading", name="issue-032.txt")).to_be_visible()
        page.go_back()
        check_position(before)

        page.goto("/files")
        expect(query).to_have_value("")
        expect(page.get_by_role("button", name="Clear filters")).to_have_count(0)
        assert not errors


def test_return_to_collections_overview(isolated_library):
    with dashboard_page(isolated_library, "return-to-collections") as page:
        for index in range(65):
            assert page.request.post("/api/collections", data={
                "name": f"Collection {index:02}", "description": "Meeting minutes and annual reports. " * 4,
            }).ok
        page.goto("/collections")
        cards = page.get_by_role("link", name=re.compile("^Collection [0-9]"))
        expect(cards).to_have_count(30)
        cards.last.scroll_into_view_if_needed()
        expect(cards).to_have_count(60)
        card = cards.nth(40)
        card.evaluate("node => node.scrollIntoView({block: 'center'})")
        before = card.bounding_box()["y"]
        assert page.evaluate("scrollY") > 500
        card.click()
        crumbs = page.get_by_role("navigation", name="Breadcrumbs")
        crumbs.get_by_role("link", name="Collections", exact=True).click()
        expect(cards).to_have_count(60)
        expect(card).to_be_in_viewport()
        assert abs(card.bounding_box()["y"] - before) <= 1
