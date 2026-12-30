"""Bundled full-page Tesseract with conservative reading order."""

from osii.processor_sdk import create_processor_app

from .plain import SUPPORTED_LANGUAGES as SUPPORTED_LANGUAGES
from .plain import PlainTesseractExtractor, ready
from .reading_order import reading_order


class LocalTesseractPageExtractor(PlainTesseractExtractor):
    """Keep the plain processor's page, timeout and provenance contract."""

    descriptor = PlainTesseractExtractor.descriptor.model_copy(deep=True)
    descriptor.name = "local.tesseract-page-ocr"
    descriptor.version = "1.3.0"
    descriptor.display_name = "Tesseract OCR — full page"
    descriptor.description = (
        "Reads each page once, with word boxes and confidence. Reorders clear English "
        "columns and ruled tables without OpenCV."
    )
    descriptor.config_schema["properties"]["reading_order"] = {
        "type": "string",
        "title": "Reading order",
        "enum": ["native", "auto"],
        "default": "auto",
        "description": (
            "Auto reads clear English columns and ruled tables in layout order "
            "with automatic segmentation (3). Native keeps Tesseract order."
        ),
    }

    order_words = staticmethod(reading_order)


app = create_processor_app(LocalTesseractPageExtractor())
app.get("/ready")(ready)
