"""Exercise the default local route and durable retry using SDK responses."""

import json
import tomllib

import pytest

from osii.domain.processing.jobs import (
    claim_next_queue_job, complete_queue_job, configure_job_store, get_run,
)
from osii.processor_sdk import ExtractionResponse, ProcessorDescriptor, TextSegment
from osii.processors import remote
from osii.processors.pdf_pages import PAGE_OCR
from osii.worker import execute_job


def _segment(page, text, **origin):
    return TextSegment(id=f"page-{page}", text=text, source_origin={"page": page, **origin})


@pytest.mark.parametrize("failure", ["offline", "wrong_page", None])
def test_mixed_pages_keep_native_and_retry_ocr(client, temp_data_root, temp_osii_root, monkeypatch, failure):
    source = temp_data_root / "combined.pdf"
    source.write_bytes(b"%PDF-test")
    configure_job_store(temp_osii_root)
    calls = []

    def descriptor(name, kind):
        return dict(name=name, kind=kind, display_name=name, version="1.0.0",
                    description="Test reader", base_url="http://reader.test/" + name,
                    capabilities={"file_extensions": [".pdf"]})

    def extract(self, request):
        name = self.base_url.rsplit("/", 1)[1]
        calls.append(name)
        details = descriptor(name, "extractor")
        details.pop("base_url")
        processor = ProcessorDescriptor.model_validate(details)
        metadata = {"page_count": 4, "ocr_pages": [2, 3]}
        if name == "local.native-text":
            segments = [_segment(1, "Good Ω"), _segment(2, "Folio"), _segment(4, "Final text")]
        else:
            assert name == PAGE_OCR
            assert 180 < self.timeout <= 900
            assert request.document.metadata["ocr_pages"] == [2, 3]
            if failure == "offline":
                raise remote.ProcessorClientError("OCR offline")
            segments = [_segment(1 if failure else 2, "Total 25", regions=[
                {"text": "25", "char_start": 6, "char_end": 8, "confidence": 0.9,
                 "bbox": [0.1, 0.2, 0.3, 0.4]}])]
        return ExtractionResponse(request_id=request.request_id, processor=processor,
                                  segments=segments, document_metadata=metadata)

    monkeypatch.setattr(remote, "resolve_remote_processor", descriptor)
    monkeypatch.setattr(remote.ProcessorClient, "extract", extract)
    queued = client.post("/api/runs", json={"queue_paths": [str(source)]})
    assert queued.status_code == 200, queued.text
    run_id = queued.json()["id"]

    def process():
        job = claim_next_queue_job("local-test")
        execute_job(job)
        complete_queue_job(job["id"])
        return get_run(run_id)["items"][0]

    item = process()
    obj = temp_osii_root / "objects" / item["file_id"]
    if failure:
        assert item["status"] == "partial", item
        assert PAGE_OCR in item["extract_error"]
        assert "Good Ω" in (obj / "text.txt").read_text(encoding="utf-8")
        assert "Folio" in (obj / "text.txt").read_text(encoding="utf-8")
        partial = item["extraction_variant_id"]
        failure = None
        assert client.post(f"/api/runs/{run_id}/retry").status_code == 200
        item = process()
        assert item["extraction_variant_id"] != partial
        assert (obj / "extractions" / partial / "text.txt").is_file()

    assert item["status"] == "done", item
    assert calls[-2:] == ["local.native-text", PAGE_OCR]
    text = (obj / "text.txt").read_text(encoding="utf-8")
    assert text == "Good Ω\n\nTotal 25\n\nFinal text"
    records = list(map(json.loads, (obj / "manifest.jsonl").read_text().splitlines()))
    assert [r["source_origin"]["page"] for r in records] == [1, 2, 4]
    ocr = records[1]
    assert ocr["source_origin"]["page_reader"] == PAGE_OCR
    assert ocr["source_origin"]["regions"][0]["confidence"] == 0.9
    assert text[ocr["span"]["char_start"]:ocr["span"]["char_end"]] == "Total 25"
    provenance = tomllib.loads((obj / "provenance.toml").read_text(encoding="utf-8"))
    assert provenance["config"]["pdf_ocr"]["used"] == [2]
    inspected = client.get(f"/api/admin/database/lineage/{item['file_id']}").json()
    assert inspected["document"]["page_ocr_count"] == 1
    assert inspected["text"][0]["page_ocr_count"] == 1


@pytest.mark.parametrize("explicit,missing", [(True, [2]), (False, [])])
def test_no_ocr_for_native_only_or_complete_text(client, temp_data_root, temp_osii_root,
                                                monkeypatch, explicit, missing):
    source = temp_data_root / "native.pdf"
    source.write_bytes(b"%PDF-native")
    configure_job_store(temp_osii_root)
    descriptor = ProcessorDescriptor(name="local.native-text", kind="extractor",
        version="1.1.0", display_name="PDF reader", description="Native only",
        capabilities={"file_extensions": [".pdf"]})
    calls = []

    def extract(self, request):
        calls.append(self.base_url)
        return ExtractionResponse(request_id=request.request_id, processor=descriptor,
                                  segments=[_segment(1, "Exact native text")],
                                  document_metadata={"page_count": 2 if missing else 1, "ocr_pages": missing})

    monkeypatch.setattr(remote, "resolve_remote_processor", lambda name, kind: {
        **descriptor.model_dump(mode="json"), "base_url": "http://reader.test/" + name})
    monkeypatch.setattr(remote.ProcessorClient, "extract", extract)
    run = client.post("/api/runs", json={"queue_paths": [str(source)],
        "extractor_overrides": {".pdf": "local.native-text"} if explicit else {}})
    assert run.status_code == 200, run.text
    job = claim_next_queue_job("native-test")
    execute_job(job)
    complete_queue_job(job["id"])
    assert get_run(run.json()["id"])["items"][0]["status"] == "done"
    assert calls == ["http://reader.test/local.native-text"]
