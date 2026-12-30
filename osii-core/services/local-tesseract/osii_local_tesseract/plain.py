from __future__ import annotations

import base64
from collections import Counter
import csv
from dataclasses import dataclass
import io
import os
from pathlib import Path
import shutil
import subprocess
from typing import Iterator

import pymupdf

from osii.processor_sdk import (
    Capability,
    ExtractionRequest,
    ExtractionResponse,
    Extractor,
    ProcessorDescriptor,
    ProcessorKind,
    TextSegment,
)


SUPPORTED_EXTENSIONS = [".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"]
SUPPORTED_LANGUAGES = ["eng", "fra", "deu", "spa", "jpn", "kor", "chi_sim", "ara"]


@dataclass(frozen=True, slots=True)
class Box:
    row: int
    line: tuple[int, int, int]
    number: int
    x: int
    y: int
    w: int
    h: int
    text: str
    confidence: float | None

    def inside(self, width: int, height: int) -> bool:
        return 0 <= self.x < self.x + self.w <= width and 0 <= self.y < self.y + self.h <= height


# Each entry is a unique source row and the separator BEFORE its text.
Parts = list[tuple[int, str]]


@dataclass(frozen=True)
class Order:
    parts: Parts
    applied: str
    fallback: str | None = None


def native_parts(words: list[Box]) -> Parts:
    parts = []
    previous = None
    for word in words:
        separator = ""
        if previous is not None:
            if previous == word.line:
                separator = " "
            elif previous[:2] == word.line[:2]:
                separator = "\n"
            else:
                separator = "\n\n"
        parts.append((word.row, separator))
        previous = word.line
    return parts


def _decode_document(request: ExtractionRequest) -> bytes:
    encoded = request.document.content_base64
    if not encoded:
        raise ValueError("document.content_base64 is required for Tesseract OCR")
    try:
        return base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise ValueError("document.content_base64 is not valid base64") from exc


def tesseract_executable() -> str | None:
    return os.getenv("OSII_TESSERACT_EXECUTABLE") or shutil.which("tesseract")


def _render_pages(
    source: bytes, filename: str, dpi: int, selected: list[int] | None = None,
    *, preserve_pdf_text: bool = False,
) -> Iterator[tuple[int, int, str | bytes]]:
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported Tesseract input format: {suffix or 'no extension'}")
    filetype = {
        ".jpg": "jpeg",
        ".tif": "tiff",
    }.get(suffix, suffix.removeprefix("."))
    try:
        with pymupdf.open(stream=source, filetype=filetype) as document:
            if selected is not None and (
                suffix != ".pdf" or not isinstance(selected, list) or not selected
                or any(type(n) is not int or not 1 <= n <= len(document) for n in selected)
                or selected != sorted(set(selected))
            ):
                raise ValueError("ocr_pages must be ordered, unique, one-based PDF page numbers")
            for number in selected or range(1, len(document) + 1):
                page = document[number - 1]
                # An explicit page selection may include scans with native headers only.
                if selected is None and suffix == ".pdf" and preserve_pdf_text:
                    text = page.get_text("text").strip()
                    if any(character.isalnum() for character in text):
                        yield number, len(document), text
                        continue
                image = page.get_pixmap(dpi=dpi, alpha=False)
                yield number, len(document), image.tobytes("png")
    except (RuntimeError, ValueError) as exc:
        raise ValueError(f"Could not open {filename} for page OCR: {exc}") from exc


_TSV_HEADER = (
    "level page_num block_num par_num line_num word_num left top width height conf text".split()
)


def _integer(value: str | None, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class PlainTesseractExtractor(Extractor):
    """Run ordinary Tesseract once for each complete document page."""

    descriptor = ProcessorDescriptor(
        name="local.tesseract-native",
        version="1.0.0",
        display_name="Tesseract OCR — native order",
        description=(
            "Keeps Tesseract’s original word order on each page, with word boxes and confidence."
        ),
        kind=ProcessorKind.EXTRACTOR,
        capabilities=Capability(
            media_types=["application/pdf", "image/png", "image/jpeg", "image/tiff"],
            file_extensions=SUPPORTED_EXTENSIONS,
            output_kinds=["text_segments", "ocr_text"],
        ),
        config_schema={
            "type": "object",
            "properties": {
                "language": {
                    "type": "string",
                    "enum": SUPPORTED_LANGUAGES,
                    "default": "eng",
                    "description": "Tesseract language data to use.",
                },
                "dpi": {
                    "type": "integer",
                    "minimum": 100,
                    "maximum": 400,
                    "default": 200,
                    "description": "Resolution used to render each PDF page.",
                },
                "page_segmentation_mode": {
                    "type": "integer",
                    "enum": [1, 3, 4, 6, 11, 12],
                    "default": 3,
                    "description": "Tesseract page segmentation mode; 3 is automatic.",
                },
                "preserve_pdf_text": {
                    "type": "boolean",
                    "default": False,
                    "description": "Use native PDF text where present and OCR the other pages.",
                },
            },
            "additionalProperties": False,
        },
    )

    @classmethod
    def _mode(cls, requested: str | None) -> str:
        option = cls.descriptor.config_schema["properties"].get("reading_order")
        if requested is None:
            return option["default"] if option else "native"
        if requested not in (option["enum"] if option else ["native"]):
            raise ValueError("Unsupported Tesseract reading_order")
        return requested

    @staticmethod
    def order_words(
        words: list[Box],
        rules: list[Box],
        width: int,
        height: int,
        *,
        mode: str,
        language: str,
        psm: int,
    ) -> Order:
        """Override this one hook to change the order without changing recognition."""
        return Order(native_parts(words), "native")

    @classmethod
    def _ocr_page(
        cls,
        image: bytes,
        *,
        language: str,
        dpi: int,
        page_segmentation_mode: int,
        reading_order: str | None = None,
    ) -> dict:
        executable = tesseract_executable()
        if executable is None:
            raise ValueError(
                "Tesseract is not installed or is not on PATH. Install the native "
                "Tesseract program, then restart OSII."
            )
        try:
            completed = subprocess.run(
                [
                    executable,
                    "stdin",
                    "stdout",
                    "--dpi",
                    str(dpi),
                    "-l",
                    language,
                    "--psm",
                    str(page_segmentation_mode),
                    "tsv",
                ],
                input=image,
                capture_output=True,
                check=False,
                timeout=180,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError(
                "Tesseract timed out after 180 seconds on one page; no partial extraction was saved"
            ) from exc
        if completed.returncode != 0:
            detail = completed.stderr.decode("utf-8", errors="replace").strip()[-1000:]
            raise ValueError(f"Tesseract failed: {detail or f'exit code {completed.returncode}'}")
        return cls._parse_tsv(
            completed.stdout.decode("utf-8", errors="replace"),
            language=language,
            page_segmentation_mode=page_segmentation_mode,
            reading_order=reading_order,
        )

    @classmethod
    def _parse_tsv(
        cls,
        value: str,
        *,
        reading_order: str | None = None,
        language: str = "eng",
        page_segmentation_mode: int = 3,
    ) -> dict:
        """Read the full page once and emit text and exact spans in the same pass."""
        # Literal quotes are ordinary word characters in Tesseract TSV.
        rows = csv.DictReader(io.StringIO(value), delimiter="\t", quoting=csv.QUOTE_NONE)
        if rows.fieldnames != _TSV_HEADER:
            raise ValueError(
                "Tesseract did not return word coordinates (missing TSV header). "
                "Check that the Tesseract installation includes configs/tsv and "
                "TESSDATA_PREFIX points to the full tessdata directory."
            )
        width = height = 0
        words: dict[int, Box] = {}
        rules = []
        for row in rows:
            if row["level"] == "1":
                width, height = _integer(row["width"]), _integer(row["height"])
            if row["level"] != "5":
                continue
            try:
                score = float(row["conf"] or -1)
            except ValueError:
                score = -1
            box = Box(
                row=rows.line_num,
                line=(
                    _integer(row["block_num"]),
                    _integer(row["par_num"]),
                    _integer(row["line_num"]),
                ),
                number=_integer(row["word_num"]),
                x=_integer(row["left"], -1),
                y=_integer(row["top"], -1),
                w=_integer(row["width"]),
                h=_integer(row["height"]),
                text=(row["text"] or "").strip(),
                confidence=score / 100 if 0 <= score <= 100 else None,
            )
            if box.text:
                words[box.row] = box
            elif box.inside(width, height):
                rules.append(box)

        reading_order = cls._mode(reading_order)
        order = cls.order_words(
            list(words.values()),
            rules,
            width,
            height,
            mode=reading_order,
            language=language,
            psm=page_segmentation_mode,
        )
        if Counter(row for row, _ in order.parts) != Counter(words.keys()):
            order = Order(native_parts(list(words.values())), "native", "word_id_mismatch")
        chunks, regions = [], []
        end = 0
        for row_id, separator in order.parts:
            word = words[row_id]
            chunks.extend((separator, word.text))
            start = end + len(separator)
            end = start + len(word.text)
            region = {
                "text": word.text,
                "char_start": start,
                "char_end": end,
                "offset_space": "segment-text",
                "tsv_row": word.row,
                "block_num": word.line[0],
                "par_num": word.line[1],
                "line_num": word.line[2],
                "word_num": word.number,
            }
            if word.confidence is not None:
                region["confidence"] = word.confidence
            if word.x >= 0 and word.y >= 0 and word.w > 0 and word.h > 0:
                right, bottom = word.x + word.w, word.y + word.h
                region["bbox_pixels"] = [word.x, word.y, right, bottom]
                if width > word.x and height > word.y:
                    region["bbox"] = [
                        word.x / width,
                        word.y / height,
                        min(1, right / width),
                        min(1, bottom / height),
                    ]
                    region["coordinate_space"] = "normalized-page"
            regions.append(region)
        result = {
            "text": "".join(chunks),
            "regions": regions,
            "page_width": width,
            "page_height": height,
            "reading_order_requested": reading_order,
            "reading_order": order.applied,
        }
        if order.fallback:
            result["reading_order_fallback"] = order.fallback
        scores = [region["confidence"] for region in regions if "confidence" in region]
        if scores:
            result["confidence"] = sum(scores) / len(scores)
        return result

    def extract(self, request: ExtractionRequest) -> ExtractionResponse:
        unknown = set(request.config) - self.descriptor.config_schema["properties"].keys()
        if unknown:
            raise ValueError(f"Unsupported Tesseract configuration: {', '.join(sorted(unknown))}")
        language = str(request.config.get("language", "eng"))
        if language not in SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported Tesseract language: {language}")
        dpi = int(request.config.get("dpi", 200))
        if not 100 <= dpi <= 400:
            raise ValueError("dpi must be between 100 and 400")
        page_segmentation_mode = int(request.config.get("page_segmentation_mode", 3))
        if page_segmentation_mode not in {1, 3, 4, 6, 11, 12}:
            raise ValueError("Unsupported Tesseract page segmentation mode")
        preserve_pdf_text = request.config.get("preserve_pdf_text", False)
        if not isinstance(preserve_pdf_text, bool):
            raise ValueError("preserve_pdf_text must be a boolean")

        if "reading_order" in request.config and not isinstance(
            request.config["reading_order"], str
        ):
            raise ValueError("reading_order must be a string")
        reading_order = self._mode(request.config.get("reading_order"))

        segments: list[TextSegment] = []
        blank_pages: list[int] = []
        page_count = 0
        selected = request.document.metadata.get("ocr_pages")
        pages = _render_pages(
            _decode_document(request), request.document.filename, dpi, selected,
            preserve_pdf_text=preserve_pdf_text,
        )
        for page_number, page_count, page_image in pages:
            if isinstance(page_image, str):
                segments.append(
                    TextSegment(
                        id=f"page-{page_number}",
                        text=page_image,
                        segment_type="pdf_page",
                        source_origin={
                            "source_type": "native",
                            "unit_type": "page",
                            "page": page_number,
                        },
                    )
                )
                continue
            recognized = self._ocr_page(
                page_image,
                language=language,
                dpi=dpi,
                page_segmentation_mode=page_segmentation_mode,
                reading_order=reading_order,
            )
            text = recognized["text"]
            if not text:
                blank_pages.append(page_number)
                continue
            segments.append(
                TextSegment(
                    id=f"page-{page_number}",
                    text=text,
                    segment_type="ocr_page",
                    source_origin={
                        "source_type": "ocr",
                        "unit_type": "page",
                        "page": page_number,
                        "ocr_engine": "tesseract",
                        "language": language,
                        "page_segmentation_mode": page_segmentation_mode,
                        "dpi": dpi,
                        "coordinate_space": "normalized-page",
                        **{key: value for key, value in recognized.items() if key != "text"},
                    },
                )
            )

        warnings = []
        if blank_pages:
            page_list = ", ".join(str(page) for page in blank_pages)
            warnings.append(f"Tesseract returned no text for page(s): {page_list}.")
        return ExtractionResponse(
            request_id=request.request_id,
            processor=self.descriptor,
            segments=segments,
            document_metadata={
                "page_count": page_count,
                "ocr_engine": "tesseract",
                "ocr_mode": "missing_text" if preserve_pdf_text and selected is None else "full_page",
                **({"ocr_pages": selected} if selected is not None else {}),
                "language": language,
                "dpi": dpi,
            },
            warnings=warnings,
        )


def ready():
    from fastapi.responses import JSONResponse

    executable = tesseract_executable()
    return JSONResponse(
        {
            "status": "ready" if executable else "unavailable",
            "detail": "Tesseract is available"
            if executable
            else "Native tesseract executable is missing",
        },
        status_code=200 if executable else 503,
    )
