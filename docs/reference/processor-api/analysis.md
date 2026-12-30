# Analysis

**Analysis finds patterns in evidence.** Enrichment records which lesson each
report recommends. Analysis asks which lessons recur across agencies.

## Try it in OSII-local

Start with [Structured evidence](../../concepts/tabular-extraction.md#build-evidence-from-saved-text)
if the facts are still in prose. It produces tables directly from saved text.

1. Open **Toolbox → Analysis → Compare fields** and choose the scope that owns
   a saved table. A collection and a folder have separate products.
2. Pick the table. For the [radio review](../../concepts/five-operations.md),
   choose **Lessons Learned** under **Count values in** and **Agency** under
   **Also count distinct**. Leave **Group by** empty.
3. Select **Analyze**. Open the saved finding and choose **View rows** to
   check which reports contributed to a count. **View run** opens the Queue record.

| Lesson | Rows | Distinct agencies | Agencies |
| --- | ---: | ---: | --- |
| Carry spare batteries | 2 | 2 | City Transit, Water Dept. |
| Test radios before each shift | 2 | 1 | City Transit |

**Rows** means reports only when each report has one row. A list can contain
several lessons. Each distinct value counts once per row. Matching ignores
case and repeated whitespace. Blank values are skipped and reported.
**Group by** splits the counts into separate rows for each group.
With **Also count distinct**, **Group share** divides the distinct matches
by all distinct nonblank identities in that table group, including those with
no value to count. A table containing only hits excludes files without hits.
Use **View rows** for the exact source revision. For lists with value-specific
references, the matching phrase is highlighted and links to its page.
No model is needed. For extracted text, try **Keyword frequencies** instead.

## Add an analysis processor

Start with `osii-core/osii/processors/field_counts.py`. Its computation uses
only the public SDK. For a new module, follow the [manifest guide](../../extending/processor-modules.md)
and give it a new ID. Keep `kind = "enricher"` in the manifest. In Python,
declare the purpose and input on the descriptor.

```python
from osii.processor_sdk import Capability, ProcessorDescriptor, ProcessorKind, ProcessorOperation

descriptor = ProcessorDescriptor(
    name="example.compare", version="1.0.0",
    display_name="Compare results", description="Compare values across reports.",
    kind=ProcessorKind.ENRICHER, operation=ProcessorOperation.ANALYSIS,
    input_product="table",
    capabilities=Capability(scope_types=["collection"], output_kinds=["table"]),
    config_schema={
        "type": "object", "required": ["field"],
        "properties": {"field": {"type": "string", "format": "table-column", "title": "Field"}},
    },
)
```

Implement `Enricher.enrich`. Read `request.scope.require_table()` for the
typed `TableInput` with `filename`, `revision` and `data`. Use
`request.config["field"]` for the selected column key. Return an
[EnrichmentResponse](enrichment.md) with one or more [standard artifacts](standard-artifacts.md).
Serve it with `create_processor_app`. Core discovers the method, builds the form
and tracks the result. A new table, graph or entity method needs no new route.

For **text analysis**, omit `input_product` and use `request.scope.documents`.
Core can split long scopes into multiple requests. Treat each response as a
batch result. A count for one batch cannot stand in for a whole-library total.
The bundled keyword counter combines all batches before ranking.

## Queue and provenance

`GET /api/enrichment-jobs/tools` advertises `operation` and `inputs`.
`POST /api/products/list` with the scope returns the current table revision,
columns and row count. Send its exact filename and revision to
`POST /api/enrichment-jobs/run`.

```json
{
  "enricher_name": "core.field-counts",
  "scope": {"scope_type": "collection", "collection_id": "field-reports"},
  "input_product": {"filename": "evidence.json", "revision": "revision-from-list"},
  "enricher_config": {"field": "lesson", "distinct": "agency"}
}
```

Core supplies one complete saved table in `scope.metadata.table_input` with
an empty `documents` list over `POST /v1/enrich`. The processor receives no
library access. The serialized table input and response are each limited to
4,000,000 bytes. Oversize inputs fail before queueing. Select a smaller table.

Findings use the existing product history. Each generated revision records the
processor, version, run, settings and input revision. Compare fields records
one-based input row numbers in `row_provenance[][]` under `source_origin` references.
If the table changes before publication, start a new run. Later edits flag the
finding as stale and preserve earlier revisions. This workflow accepts saved
scope tables. It does not read raw spreadsheets or join multiple products.
