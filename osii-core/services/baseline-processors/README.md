# Baseline service launcher

[run.py](run.py) dispatches one service by name. It is not a seventh
processor. For normal source use, run `make dev` or `.\scripts\osii.ps1 dev`
from the repository root. See the [service guide](../README.md) for inputs,
outputs, ports and which methods need a model.

Available commands are `extractor`, `ocr`, `synthesizer`, `embedder`,
`enricher`, and `model-bridge`. The `ocr` command is ordinary page-by-page
Tesseract; it does not use the processor's experimental OpenCV region
detection. To inspect the command list without starting anything, from the
repository root:

```bash
uv run --package osii python osii-core/services/baseline-processors/run.py --help
```

The dispatcher expects a prepared environment with the selected service's
dependencies and an `OSII_SERVICE_ROOT` containing its folder (historically
`/workspace/services`). It does not install Tesseract or download models.
Container packaging is archived; the [API guide](PROCESSOR_API.md) and each
running service's `/docs` describe requests and responses.
