"""The SDK supplies a short-lived client for the selected OSII connection."""

from osii.processor_sdk import create_openai_processor_app

from .processor import DESCRIPTOR, enrich

app = create_openai_processor_app(
    descriptor=DESCRIPTOR, handler=enrich, model_capability="chat",
)
