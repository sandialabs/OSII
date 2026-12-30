import base64
from fastapi.testclient import TestClient
from osii_local_extractor.main import app

client = TestClient(app)


def test_docx_is_closed_before_the_reader_reopens_it():
    from io import BytesIO
    from zipfile import ZipFile
    data = BytesIO()
    with ZipFile(data, "w") as package:
        package.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Portable DOCX evidence</w:t></w:r></w:p></w:body></w:document>')
    response = client.post("/v1/extract", json={"request_id": "docx-windows", "document": {
        "file_id": "docx", "filename": "document.docx", "content_base64": base64.b64encode(data.getvalue()).decode(),
    }})
    assert response.status_code == 200, response.text
    assert "Portable DOCX evidence" in response.json()["segments"][0]["text"]

def test_contract_and_text_extraction():
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/v1/descriptor").json()["name"] == "local.native-text"
    assert "/v1/extract" in client.get("/openapi.json").json()["paths"]
    response = client.post("/v1/extract", json={"request_id": "r1", "document": {"file_id": "f1", "filename": "notes.txt", "media_type": "text/plain", "content_base64": base64.b64encode(b"grounded text").decode()}})
    assert response.status_code == 200
    assert response.json()["segments"][0]["source_origin"]["unit_type"] == "chunk"

def test_invalid_payload_is_422():
    assert client.post("/v1/extract", json={}).status_code == 422


def test_pdf_extraction_records_embedded_title_and_author():
    import pymupdf

    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), "Native text")
        pdf.set_metadata({"title": "Recorded title", "author": "Recorded author"})
        content = pdf.tobytes()
    response = client.post("/v1/extract", json={
        "request_id": "pdf-properties",
        "document": {"file_id": "metadata-pdf", "filename": "notes.pdf", "media_type": "application/pdf",
                     "content_base64": base64.b64encode(content).decode()},
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["segments"][0]["text"] == "Native text"
    assert result["document_metadata"]["file_properties"] == {
        "title": "Recorded title", "author": "Recorded author",
    }


def test_pdf_reader_flags_blank_and_header_only_scans_for_ocr():
    import pymupdf

    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 200), "Short body text")
        pdf.new_page()
        page = pdf.new_page()
        page.insert_text((72, 32), "Folio 3")
        image = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 16, 16), False)
        image.clear_with(127)
        page.insert_image(page.rect, pixmap=image)
        page.set_rotation(90)
        content = pdf.tobytes()
    response = client.post("/v1/extract", json={
        "request_id": "pdf-pages",
        "document": {"file_id": "scan", "filename": "scan.pdf", "media_type": "application/pdf",
                     "content_base64": base64.b64encode(content).decode()},
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["document_metadata"]["page_count"] == 3
    assert result["document_metadata"]["ocr_pages"] == [2, 3]
    assert [segment["text"] for segment in result["segments"]] == ["Short body text", "Folio 3"]


def test_office_extraction_records_only_embedded_title_and_author():
    from io import BytesIO
    from zipfile import ZipFile

    content = BytesIO()
    with ZipFile(content, "w") as package:
        package.writestr("word/document.xml", """
            <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
                <w:body><w:p><w:r><w:t>Native Word text</w:t></w:r></w:p></w:body>
            </w:document>
        """)
        package.writestr("docProps/core.xml", """
            <cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
                                xmlns:dc="http://purl.org/dc/elements/1.1/">
                <dc:title>Word title</dc:title><dc:creator>Word author</dc:creator><dc:subject>Subject</dc:subject>
            </cp:coreProperties>
        """)
    response = client.post("/v1/extract", json={
        "request_id": "office-properties",
        "document": {"file_id": "metadata-docx", "filename": "notes.docx",
                     "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                     "content_base64": base64.b64encode(content.getvalue()).decode()},
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["segments"][0]["text"] == "Native Word text"
    assert result["document_metadata"]["file_properties"] == {"title": "Word title", "author": "Word author"}


def test_mixed_pdf_flags_missing_body_but_keeps_short_native_text():
    import pymupdf

    with pymupdf.open() as pdf:
        image = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 32, 32), False)
        image.clear_with(180)
        for caption, y in [("Readable", 400), ("17", 780), ("", 0), ("Title", 40)]:
            page = pdf.new_page(width=600, height=800)
            if caption:
                page.insert_text((72, y), caption)
            if caption != "Title":
                page.insert_image((50, 100, 550, 600), pixmap=image)
        content = pdf.tobytes()
    response = client.post("/v1/extract", json={
        "request_id": "mixed", "document": {"file_id": "pdf", "filename": "mixed.pdf",
            "media_type": "application/pdf", "content_base64": base64.b64encode(content).decode()},
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["document_metadata"]["ocr_pages"] == [2, 3]
    assert [segment["text"] for segment in result["segments"]] == ["Readable", "17", "Title"]
