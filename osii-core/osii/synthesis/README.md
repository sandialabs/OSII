# Synthesis: saved text to a shorter account

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
See the exact message a model would receive and a sample response. No model is
called.

For a first comparison, use **Create a summary** on the NIST paper. A
[cited excerpt](../../services/local-synthesizer/README.md) copies the
beginning. A [model-backed summary](../processors/synthesis.py) can cover
the definition several pages in. Check its wording and sources. The model
receives text and any supplied guidance; it may omit details.

**Suggest metadata** can run separately without generating a summary.
[Compare the two prompts' inputs](../../services/model-provider-bridge/README.md).
A [wiki](../../../osii-processor-modules/llm-wiki-enrichers/README.md) also
synthesizes information, but returns an enrichment product, not a summary.

## Reading older workflows

These Python methods are not additional services you need to start:

- [describe](file/describe.py) asks a chat model to characterize an opening
  sample. [recursive](file/recursive.py) cleans text, summarizes sections
  and combines them, so it can make several model calls.
- [image_describe](file/image_describe.py) sends an extracted image to a
  compatible model for a description, not a faithful OCR transcript.
- [Folder methods](folder_registry.py) work from a folder overview.
  A folder description does not show that every original was read.
- The older first-N methods copy opening text for compatibility checks.
  They are not AI summaries or recommended for normal runs.
