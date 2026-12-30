# Local extractive-preview synthesizer

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
Compare the quoted excerpt with the original. Notice which sentence gets left
out.

Use this to check **what the reader actually captured**. For a file, folder,
collection or library, it takes the beginning of each supplied text, collapses
whitespace and adds a filename heading. It defaults to 1,000 characters per
document (`max_chars_per_document`). Citations point to the original character
range when a file ID is present. Empty texts are skipped.

**Try it:** preview a long report with a cover page. Expect the cover, not
the conclusions. For one file a suitable opening line can become a display
title. That is a rule, not an inferred author, date or publication title.
Use [AI synthesis](../model-provider-bridge/README.md) for interpretation.
[How the excerpt is selected](../../osii/processors/text.py).

Processor API v1 service `local.extractive-preview`. Run `make dev`
and open <http://localhost:8093/docs>. `POST /v1/synthesize` returns
deterministic Markdown excerpts plus source citations. It is deliberately
labelled an extractive preview, not AI-generated synthesis.
