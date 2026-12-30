from __future__ import annotations

import base64

from fastapi.testclient import TestClient
import pymupdf
import pytest

from osii_local_tesseract import main, plain, reading_order
from osii_local_tesseract.main import LocalTesseractPageExtractor as Processor


client = TestClient(main.app)
HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"


def _pdf_with_two_pages() -> bytes:
    document = pymupdf.open()
    document.new_page()
    document.new_page()
    value = document.tobytes()
    document.close()
    return value


def _request() -> dict:
    return {
        "request_id": "ocr-1",
        "document": {
            "file_id": "file-1",
            "filename": "scanned.pdf",
            "media_type": "application/pdf",
            "content_base64": base64.b64encode(_pdf_with_two_pages()).decode(),
        },
    }


def test_contract_and_page_provenance(monkeypatch):
    calls = []

    def fake_ocr(image, *, language, dpi, page_segmentation_mode, reading_order):
        calls.append((image, language, dpi, page_segmentation_mode, reading_order))
        return {
            "text": f"Text from page {len(calls)}",
            "regions": [
                {
                    "text": "Text",
                    "bbox": [0.1, 0.2, 0.4, 0.3],
                    "confidence": 0.9,
                    "char_start": 0,
                    "char_end": 4,
                }
            ],
            "page_width": 1000,
            "page_height": 1400,
        }

    monkeypatch.setattr(Processor, "_ocr_page", staticmethod(fake_ocr))

    assert client.get("/health").json() == {"status": "ok"}
    descriptor = client.get("/v1/descriptor").json()
    assert descriptor["name"] == "local.tesseract-page-ocr"
    assert "ocr_text" in descriptor["capabilities"]["output_kinds"]
    assert "OpenCV" in descriptor["description"]
    assert descriptor["config_schema"]["properties"]["reading_order"]["default"] == "auto"
    assert "/v1/extract" in client.get("/openapi.json").json()["paths"]

    response = client.post("/v1/extract", json=_request())

    assert response.status_code == 200
    body = response.json()
    assert [segment["id"] for segment in body["segments"]] == ["page-1", "page-2"]
    assert body["segments"][1]["source_origin"]["page"] == 2
    assert body["document_metadata"]["ocr_mode"] == "full_page"
    assert len(calls) == 2
    assert all(
        call[-1] == descriptor["config_schema"]["properties"]["reading_order"]["default"]
        for call in calls
    )
    assert body["segments"][0]["source_origin"]["regions"][0]["bbox"] == [0.1, 0.2, 0.4, 0.3]
    assert body["segments"][0]["source_origin"]["coordinate_space"] == "normalized-page"


def test_invalid_payload_and_unknown_config_are_422():
    assert client.post("/v1/extract", json={}).status_code == 422
    request = _request()
    request["config"] = {"opencv_threshold": 123}
    response = client.post("/v1/extract", json=request)
    assert response.status_code == 422
    assert "Unsupported Tesseract configuration" in response.json()["detail"]


def test_preserve_pdf_text_only_ocr_pages_without_native_text(monkeypatch):
    with pymupdf.open() as doc:
        doc.new_page().insert_text((72, 80), "Born digital")
        doc.new_page()
        payload = doc.tobytes()
    calls = []

    def ocr(image, **_):
        calls.append(image)
        return {"text": "Read by OCR"}

    monkeypatch.setattr(Processor, "_ocr_page", staticmethod(ocr))
    request = _request()
    request["document"]["content_base64"] = base64.b64encode(payload).decode()
    request["config"] = {"preserve_pdf_text": True}
    result = client.post("/v1/extract", json=request).json()
    assert result["document_metadata"]["ocr_mode"] == "missing_text"
    assert [segment["text"] for segment in result["segments"]] == ["Born digital", "Read by OCR"]
    assert [segment["source_origin"]["page"] for segment in result["segments"]] == [1, 2]
    assert [segment["source_origin"]["source_type"] for segment in result["segments"]] == ["native", "ocr"]
    assert len(calls) == 1


def test_explicit_pdf_selection_ocr_keeps_original_page_numbers_and_reads_past_headers(monkeypatch):
    with pymupdf.open() as doc:
        doc.new_page().insert_text((72, 200), "Born digital")
        doc.new_page().insert_text((72, 32), "Folio 2")
        doc.new_page()
        payload = doc.tobytes()
    calls = []

    def ocr(image, **_):
        calls.append(image)
        return {"text": "Read the body"}

    monkeypatch.setattr(Processor, "_ocr_page", staticmethod(ocr))
    request = _request()
    request["document"]["content_base64"] = base64.b64encode(payload).decode()
    request["document"]["metadata"] = {"ocr_pages": [2]}
    request["config"] = {"preserve_pdf_text": True}
    result = client.post("/v1/extract", json=request).json()
    assert result["document_metadata"]["page_count"] == 3
    assert result["document_metadata"]["ocr_pages"] == [2]
    assert [segment["text"] for segment in result["segments"]] == ["Read the body"]
    assert result["segments"][0]["source_origin"]["page"] == 2
    assert len(calls) == 1


@pytest.mark.parametrize("pages", [[], [0], [3], [1, 1], [2, 1], [True], [False], "1", "2"])
def test_invalid_pdf_selection_is_rejected(pages):
    request = _request()
    request["document"]["metadata"] = {"ocr_pages": pages}
    response = client.post("/v1/extract", json=request)
    assert response.status_code == 422
    assert "ocr_pages" in response.json()["detail"]


def test_readiness_distinguishes_missing_native_ocr_from_http_liveness(monkeypatch):
    monkeypatch.delenv("OSII_TESSERACT_EXECUTABLE", raising=False)
    monkeypatch.setattr(plain.shutil, "which", lambda _: None)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 503
    monkeypatch.setenv("OSII_TESSERACT_EXECUTABLE", "/bundled/tesseract")
    assert client.get("/ready").json()["status"] == "ready"
    monkeypatch.delenv("OSII_TESSERACT_EXECUTABLE")
    monkeypatch.setattr(plain.shutil, "which", lambda _: "/synthetic/tesseract")
    assert client.get("/ready").json()["status"] == "ready"


def test_tsv_retains_word_confidence_boxes_and_exact_text_offsets():
    value = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    value += "1\t1\t0\t0\t0\t0\t0\t0\t1000\t2000\t-1\t\n"
    value += "5\t1\t1\t1\t1\t1\t100\t200\t150\t50\t96.5\tHello\n"
    value += "5\t1\t1\t1\t1\t2\t270\t200\t130\t50\t0\tworld\n"
    value += "5\t1\t1\t1\t2\t1\t100\t300\t80\t50\t-1\tNext\n"
    result = Processor._parse_tsv(value)
    assert result["text"] == "Hello world\nNext"
    assert result["regions"][0]["bbox"] == [0.1, 0.1, 0.25, 0.125]
    assert result["regions"][0]["confidence"] == 0.965
    assert result["regions"][1]["confidence"] == 0
    assert "confidence" not in result["regions"][2]
    for region in result["regions"]:
        assert result["text"][region["char_start"] : region["char_end"]] == region["text"]


@pytest.mark.parametrize("bundled", [None, "/bundled OCR/tesseract.exe"])
def test_ocr_invokes_tsv_output_with_native_program(monkeypatch, bundled):
    from types import SimpleNamespace

    if bundled:
        monkeypatch.setenv("OSII_TESSERACT_EXECUTABLE", bundled)
    else:
        monkeypatch.delenv("OSII_TESSERACT_EXECUTABLE", raising=False)
    monkeypatch.setattr(plain.shutil, "which", lambda _: "/native/tesseract")
    calls = []

    def run(arguments, **kwargs):
        calls.append((arguments, kwargs))
        return SimpleNamespace(returncode=0, stdout=HEADER.encode(), stderr=b"")

    monkeypatch.setattr(plain.subprocess, "run", run)
    assert (
        Processor._ocr_page(b"image", language="eng", dpi=200, page_segmentation_mode=3)["text"]
        == ""
    )
    assert calls[0][0][0] == (bundled or "/native/tesseract")
    assert calls[0][0][-1] == "tsv"
    assert calls[0][1]["creationflags"] == (
        plain.subprocess.CREATE_NO_WINDOW if plain.os.name == "nt" else 0
    )


def test_tesseract_page_timeout_is_actionable(monkeypatch):
    import subprocess

    monkeypatch.setattr(plain.shutil, "which", lambda _: "/native/tesseract")

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("tesseract", 180)

    monkeypatch.setattr(plain.subprocess, "run", timeout)
    import pytest

    with pytest.raises(ValueError, match="timed out.*no partial extraction"):
        Processor._ocr_page(b"image", language="eng", dpi=200, page_segmentation_mode=3)


def test_literal_quotes_do_not_absorb_coordinates_from_following_rows():
    header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    value = header + "1\t1\t0\t0\t0\t0\t0\t0\t1000\t2000\t-1\t\n"
    words = ['"A', "quoted", 'title"', '"', "end"]
    for number, word in enumerate(words):
        value += f"5\t1\t1\t1\t1\t{number}\t100\t200\t150\t50\t96.5\t{word}\n"
    result = Processor._parse_tsv(value)
    assert result["text"] == " ".join(words)
    assert [region["text"] for region in result["regions"]] == words
    for region in result["regions"]:
        assert result["text"][region["char_start"] : region["char_end"]] == region["text"]
        assert region["bbox"] == [0.1, 0.1, 0.25, 0.125]


def _page(*rows):
    value = HEADER + "1\t1\t0\t0\t0\t0\t0\t0\t600\t800\t-1\t\n"
    for i, (line, x, y, width, height, text) in enumerate(rows, start=1):
        value += f"5\t1\t1\t1\t{line}\t{i}\t{x}\t{y}\t{width}\t{height}\t{i % 100}\t{text}\n"
    return value


def _columns():
    rows = [(1, 10, 10, 560, 18, '"Bulletin"')]
    for i in range(3):
        for x, label in ((20, "East"), (330, "West")):
            for j, word in enumerate([label, "report", f"part{i}"]):
                rows.append((i + 2, x + j * 60, 80 + 17 * i, 50, 10, word))
    return _page(*rows, (5, 20, 300, 550, 12, "Footer"))


def _table():
    rules = [(1, 10, y, 580, 2, " ") for y in (50, 110, 170)]
    rules += [(1, x, 50, 2, 122, "") for x in (10, 290, 590)]
    return _page(
        *rules,
        (2, 20, 65, 70, 10, "Maple"),
        (3, 20, 81, 65, 10, "Lane"),
        (4, 20, 120, 80, 10, "Pine"),
        (5, 320, 65, 34, 10, "OPEN"),
        (6, 320, 120, 34, 10, "OPEN"),
    )


def _evidence(result):
    rows = {}
    for region in result["regions"]:
        assert result["text"][region["char_start"] : region["char_end"]] == region["text"]
        assert region["offset_space"] == "segment-text"
        assert region["tsv_row"] not in rows
        rows[region["tsv_row"]] = {k: v for k, v in region.items() if not k.startswith("char_")}
    return rows


def test_columns_read_down_between_spanning_heading_and_footer():
    tsv = _columns()
    native = Processor._parse_tsv(tsv, reading_order="native")
    assert native["text"] == (
        '"Bulletin"\nEast report part0 West report part0\nEast report part1 West report part1'
        "\nEast report part2 West report part2\nFooter"
    )
    auto = Processor._parse_tsv(tsv, reading_order="auto")
    assert auto["text"] == (
        '"Bulletin"\n\nEast report part0\nEast report part1\nEast report part2'
        "\n\nWest report part0\nWest report part1\nWest report part2\n\nFooter"
    )
    assert auto["reading_order"] == "columns"
    assert _evidence(auto) == _evidence(native)
    assert len(auto["regions"]) == 20


def test_intersecting_rules_keep_wrapped_cells_and_distinguish_repeated_words():
    native = Processor._parse_tsv(_table(), reading_order="native")
    auto = Processor._parse_tsv(_table(), reading_order="auto")
    assert native["text"] == "Maple\nLane\nPine\nOPEN\nOPEN"
    assert auto["text"] == "Maple Lane\tOPEN\nPine\tOPEN"
    assert auto["reading_order"] == "ruled_table"
    assert _evidence(auto) == _evidence(native)
    assert len(auto["regions"]) == 5
    values = [r for r in auto["regions"] if r["text"] == "OPEN"]
    assert [(r["bbox_pixels"][1], r["confidence"], r["tsv_row"]) for r in values] == [
        (65, 0.1, 12),
        (120, 0.11, 13),
    ]
    assert values[1]["bbox"] == [320 / 600, 120 / 800, 354 / 600, 130 / 800]


@pytest.mark.parametrize(
    ("tsv", "options", "reason"),
    [
        (_columns(), {"language": "fra"}, "unsupported_language_or_psm"),
        (_columns(), {"page_segmentation_mode": 6}, "unsupported_language_or_psm"),
        (_columns().replace("West", "西"), {}, "unsupported_script"),
        (_columns().replace("\t600\t800\t", "\t0\t800\t"), {}, "invalid_geometry"),
        (_columns().replace("\t330\t", "\t\t"), {}, "invalid_geometry"),
        (_table().replace("\t290\t50\t", "\t290\t340\t"), {}, "ambiguous_grid"),
        (_table().replace("\t320\t", "\t280\t"), {}, "ambiguous_grid"),
        (_page((1, 20, 40, 30, 10, "Plain"), (1, 60, 40, 10, 10, "text")), {}, "no_clear_columns"),
        (
            _page(
                *[
                    (i, x, 30 + i * 15, 40, 10, word)
                    for i in range(8)
                    for x, word in [(20, "County"), (220, "114"), (420, "OPEN")]
                ]
            ),
            {},
            "no_clear_columns",
        ),
    ],
)
def test_uncertain_pages_use_native_order(tsv, options, reason):
    native = Processor._parse_tsv(tsv, reading_order="native")
    result = Processor._parse_tsv(tsv, reading_order="auto", **options)
    assert result["reading_order_fallback"] == reason
    assert result["reading_order"] == "native"
    assert result["text"] == native["text"]
    assert _evidence(result) == _evidence(native)


def test_lost_or_duplicate_word_falls_back(monkeypatch):
    monkeypatch.setattr(
        reading_order, "_flow", lambda words, scale: [(words[0].row, "")] * len(words)
    )
    result = Processor._parse_tsv(_columns(), reading_order="auto")
    assert result["reading_order_fallback"] == "word_id_mismatch"
    assert result["text"] == Processor._parse_tsv(_columns(), reading_order="native")["text"]


def test_request_order_and_blank_page_provenance(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(plain.shutil, "which", lambda _: "/native/tesseract")
    outputs = iter([_page(), _table()] * 2)
    monkeypatch.setattr(
        plain.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(
            returncode=0,
            stdout=next(outputs).encode(),
            stderr=b"",
        ),
    )
    for mode in ("auto", "native"):
        response = client.post(
            "/v1/extract", json={**_request(), "config": {"reading_order": mode}}
        )
        assert response.status_code == 200
        result = response.json()
        assert result["warnings"] == ["Tesseract returned no text for page(s): 1."]
        (segment,) = result["segments"]
        assert segment["id"] == "page-2"
        origin = segment["source_origin"]
        assert origin["page"] == 2
        assert origin["reading_order_requested"] == mode
        assert origin["reading_order"] == ("ruled_table" if mode == "auto" else "native")
        assert result["document_metadata"]["ocr_mode"] == "full_page"
    monkeypatch.undo()
    invalid = client.post("/v1/extract", json={**_request(), "config": {"reading_order": "guess"}})
    assert invalid.status_code == 422


@pytest.mark.parametrize("output", [b"Ordinary text\n", b"level\ttext\n", b""])
def test_successful_cli_without_tsv_gives_repair_instructions(monkeypatch, output):
    from types import SimpleNamespace

    monkeypatch.setattr(plain.shutil, "which", lambda _: "/native/tesseract")
    monkeypatch.setattr(
        plain.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(
            returncode=0,
            stdout=output,
            stderr=b"",
        ),
    )
    with pytest.raises(ValueError, match="configs/tsv.*TESSDATA_PREFIX"):
        Processor._ocr_page(b"image", language="eng", dpi=200, page_segmentation_mode=3)


def test_pdf_page_selection_skips_rendering_and_preserves_numbers(monkeypatch):
    rendered = []
    original = pymupdf.Page.get_pixmap

    def render(page, **kwargs):
        rendered.append(page.number + 1)
        return original(page, **kwargs)

    monkeypatch.setattr(pymupdf.Page, "get_pixmap", render)
    monkeypatch.setattr(Processor, "_ocr_page", staticmethod(lambda *_a, **_kw: {"text": "Two"}))
    request = _request()
    request["document"]["metadata"] = {"ocr_pages": [2]}
    result = client.post("/v1/extract", json=request).json()
    assert rendered == [2]
    assert result["segments"][0]["source_origin"]["page"] == 2
    assert result["segments"][0]["id"] == "page-2"
    assert result["document_metadata"]["page_count"] == 2
    assert result["document_metadata"]["ocr_pages"] == [2]
