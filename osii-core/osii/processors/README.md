# Which processor should I use?

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
Count colors in a tiny table. See how the tool groups Blue and blue.

Start with one file and inspect the result before adding the next step.
These are shared implementations and adapters, not services to launch here.

| Question | Method | Check the result |
| --- | --- | --- |
| Can I already select the words? | [Native extraction](../../services/local-extractor/README.md) | Check for missing image-only pages. |
| Do I need to read pixels? | [Tesseract OCR](../../services/local-tesseract/README.md) | Check page boxes, column order and numbers. |
| What did extraction capture? | [Source excerpt](../../services/local-synthesizer/README.md) | This copies opening words, not conclusions. |
| What does the report say? | [AI synthesis](synthesis.py) | Long text is summarized in windows and combined. Check citations. |
| Who issued it, and when? | [Suggest metadata](../../services/model-provider-bridge/README.md) | Check the source, especially dates. |
| What words occur often? | [Core enrichments](../enrichment/README.md) | Compare repeated words with document counts. |
| How many rows have this value? | [Compare fields](field_counts.py) | Follow the count back to the saved input rows. |

## Compare fields

This analysis reads a **saved table revision**, not a CSV file or the text
of a PDF. Pick the column to count. For example, count `target_class` in
the [combined Iris table](../../../osii-processor-modules/tabular-dataset-processors/README.md).
You should see three values with 50 rows each, not 150 different classes.
It ignores blank values, merges differences in case and whitespace and counts
a repeated value within one list cell only once per row.

**Group by** splits counts by another column. **Also count distinct** counts
different identifiers, such as source files, instead of treating every mention
as a separate document. With both selected, the share uses all distinct IDs
in that group as its denominator. No model is involved.

## Where the work happens

[text.py](text.py) implements the preview and per-document statistics.
[document_metadata.py](document_metadata.py) builds the prompt and checks
quotes. [remote.py](remote.py) adapts Processor API services to Core. Core
handles storage; calling a service directly does not add a library record.
See [service addresses](../../services/README.md) and
[optional methods](../../../osii-processor-modules/README.md).
