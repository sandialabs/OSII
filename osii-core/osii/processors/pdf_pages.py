"""Complete a native PDF response using only the pages it flagged for OCR."""

from collections.abc import Callable, Container
from uuid import uuid4

from osii.processor_sdk import ExtractionRequest, ExtractionResponse, TextSegment


PAGE_OCR = "local.tesseract-page-ocr"


def _by_page(response: ExtractionResponse, allowed: Container[int]) -> dict[int, TextSegment]:
    result = {}
    for segment in response.segments:
        page = segment.source_origin.get("page")
        if type(page) is not int or page not in allowed or page in result:
            raise ValueError("Unexpected or duplicate PDF page in processor response")
        result[page] = segment.model_copy(update={"source_origin": {
            **segment.source_origin, "page_reader": response.processor.name,
            "page_reader_version": response.processor.version,
        }})
    return result


def complete_pdf_pages(
    request: ExtractionRequest,
    native: ExtractionResponse,
    settings: dict,
    recognize: Callable[[ExtractionRequest], ExtractionResponse],
) -> dict:
    """Validate both page maps before changing the native result. Keep blanks native."""
    pages = native.document_metadata["ocr_pages"]
    total = native.document_metadata["page_count"]
    if (type(total) is not int or not isinstance(pages, list)
            or any(type(n) is not int or not 1 <= n <= total for n in pages)
            or pages != sorted(set(pages))):
        raise ValueError("Invalid OCR page selection from the PDF reader")
    merged = _by_page(native, range(1, total + 1))
    followup = ExtractionRequest(
        request_id=str(uuid4()),
        document=request.document.model_copy(update={"metadata": {
            **request.document.metadata, "ocr_pages": pages,
        }}),
        config=settings,
    )
    ocr = recognize(followup)
    if (ocr.request_id != followup.request_id or ocr.processor.name != PAGE_OCR
            or ocr.document_metadata.get("page_count") != total
            or ocr.document_metadata.get("ocr_pages") != pages):
        raise ValueError("OCR response does not match the requested PDF pages")
    recognized = _by_page(ocr, set(pages))
    used = [n for n in pages if n in recognized and recognized[n].text.strip()]
    merged.update({n: recognized[n] for n in used})
    if len({s.id for s in merged.values()}) != len(merged):
        raise ValueError("Duplicate segment identifier across PDF readers")
    native.segments = [merged[n] for n in sorted(merged)]
    native.warnings.extend(ocr.warnings)
    return {"reader": PAGE_OCR, "version": ocr.processor.version,
            "requested": pages, "used": used, "settings": settings}
