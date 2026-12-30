# Core-owned local services

Start OSII from the repository root with `make dev` or
`.\scripts\osii.ps1 dev`. **Services** shows which processors actually
started. Opening a service's `/docs` shows its interface; it does not run it.

| What do I want? | Processor and default port | Extra requirement |
| --- | --- | --- |
| Read existing text and embedded properties | [Native text](local-extractor/README.md) · 8092 | None |
| Turn page images into words and boxes | [Tesseract](local-tesseract/README.md) · 8080 | Tesseract executable and language data |
| See the start of each text with citations | [Excerpt preview](local-synthesizer/README.md) · 8093 | None |
| Compare wording as numerical vectors | [Lexical hashing](local-embedder/README.md) · 8085 | None; not semantic |
| See document lengths and common words | [Statistics](local-enricher/README.md) · 8094 | None |
| Suggest metadata, summarize, chat or embed with a model | [Provider bridge](model-provider-bridge/README.md) · 8095 | Compatible model for the task |

They are grouped inside `osii-core/` because the standard installation starts
and tests them with Core. Each still has its own package, descriptor, API,
tests, port, and process boundary. None writes `.osii`; Core sends bounded
requests and commits validated results.

Optional OCR, dataset-specific, experimental, and heavyweight model services
belong in [`../../osii-processor-modules/`](../../osii-processor-modules/README.md) instead.

See also [Core tools](../osii/processors/README.md) and the
[one-tool demo](../../scripts/demo-data/README.md).
