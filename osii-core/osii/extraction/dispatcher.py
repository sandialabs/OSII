from pathlib import Path

from osii.domain.storage.filesystem import resolve_path
from osii.domain.file_visibility import EXCLUDED_MESSAGE, excluded_source, managed_roots
from osii.domain.processing.extractor_selection import require_source_type

from osii.extraction.banyan_extractor import PdfDefaultExtractor
from osii.extraction.native_text_extractor import NativeTextExtractor


def dispatch_extract(
    *,
    extractor_name: str,
    source_path: Path,
    data_volume_root: Path,
    osii_store: Path,
    expert_context: str | None = None,
    extractor_config: dict | None = None,
    pdf_ocr_config: dict | None = None,
) -> dict:
    if excluded_source(resolve_path(source_path), managed_roots(osii_store)):
        raise ValueError(EXCLUDED_MESSAGE)
    if extractor_name == "native_text":
        extractor = NativeTextExtractor()
    elif extractor_name in {"banyan_ingest", "banyan-extract", "banyan", "pdf_default"}:
        extractor = PdfDefaultExtractor()
    else:
        from osii.processors.remote import RemoteExtractor, resolve_remote_processor

        descriptor = resolve_remote_processor(extractor_name, "extractor")
        require_source_type(source_path, descriptor.get("capabilities") or {}, extractor_name)
        extractor = RemoteExtractor(descriptor, pdf_ocr_config=pdf_ocr_config)

    return extractor.extract(
        source_path=source_path,
        data_volume_root=data_volume_root,
        osii_store=osii_store,
        expert_context=expert_context,
        extractor_config=extractor_config,
    )
