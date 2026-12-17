from fastapi import FastAPI

from osii.processor_sdk import create_processor_app

from .generator import DatacardGenerator

processor = DatacardGenerator()
app: FastAPI = create_processor_app(processor)


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"status": "ready"}
