# OSII tabular dataset processors

**Try [demo.py](demo.py)** from this folder:
`uv run --python 3.12 python demo.py`.
Read two tiny CSVs, combine their rows, then find a labeled value in a note.

These Python services turn source data and saved text into tables with
references back to the documents. Each can run independently.

- `extractor` (`toolchest.csv-table`) reads one CSV file, returns a normal text
  segment for every row, and produces an OSII standard `table` artifact with
  row-level source-line provenance.
- `enricher` (`toolchest.collection-table`) combines compatible rows already
  extracted from an explicit OSII scope, retaining source-file and character
  provenance for every merged row.
- `evidence` (`toolchest.structured-evidence`) identifies candidate credits,
  labeled values, exact phrases and recurring language in saved text.
  [Try it with Compare fields](../../docs/concepts/tabular-extraction.md#build-evidence-from-saved-text).

These services have no direct access to the library. OSII Core
passes an explicit request, validates the typed result, and commits it.
See [the embedded Processor API contract](docs/OSII_PROCESSOR_API.md).

## Try one method at a time

All three run locally without a model. Use the [demo data](../../scripts/demo-data/README.md).

1. **CSV dataset table extractor** (8097): select one file from
   `example-datasets/iris/data/`. Use the CSV **table** method, not plain
   text. Check for 50 measurement rows with a `target_class` column.
   The first line supplies headers. Check truncation warnings for large
   files; the default cap is 5,000 rows per input.
2. **Dataset collection table** (8098): repeat extraction for the other
   two CSVs, then choose their folder. The method reads JSON rows in saved
   text, not the original spreadsheets. Expect 150 rows with source filenames.
   The default cap is 10,000 combined rows per request. A plain-text CSV
   won't have the expected rows. Check skipped files before counting.
   Try [Compare fields](../../osii-core/osii/processors/README.md#compare-fields)
   on the result.
3. **Structured evidence** (8115): instead of a CSV, use saved NIST paper
   text. Enter `cloud computing` under **Exact phrases** and inspect a
   match in context. Role and label rules look for patterns, not implied
   meaning. No match can also mean a line break or OCR error disrupted a phrase.

See [CSV parsing and merging](tabular_processors/processors.py).

## Extend structured evidence

Start with [evidence.py](tabular_processors/evidence.py) and
[the processor tests](tests/test_evidence.py). Add a literal matcher, declare
its options and return a table with window-relative evidence spans.
Keep the table schema stable even when a batch has no matches.
Core combines the batches and checks input revisions before publishing.
For a separate method, add a new entry in [the manifest](processor-module.toml).

The evidence service uses port 8115. Set `OSII_ENABLE_STRUCTURED_EVIDENCE=false`
to omit it from local startup. No language model is required.

## Development and tests

From the OSII root, these commands work in macOS/Linux and Windows PowerShell.
Each run uses an isolated uv environment rather than Core's environment:

```bash
uv run --no-project --python 3.12 --with-editable osii-core --with-editable osii-processor-modules/tabular-dataset-processors --with pytest python -m pytest osii-processor-modules/tabular-dataset-processors/tests -q
uv run --no-project --python 3.12 --with-editable osii-core --with-editable osii-processor-modules/tabular-dataset-processors python osii-processor-modules/tabular-dataset-processors/run.py extractor --host 127.0.0.1
```

The last command stays running. Start the enricher in a second terminal:

```bash
uv run --no-project --python 3.12 --with-editable osii-core --with-editable osii-processor-modules/tabular-dataset-processors python osii-processor-modules/tabular-dataset-processors/run.py enricher --host 127.0.0.1
```
