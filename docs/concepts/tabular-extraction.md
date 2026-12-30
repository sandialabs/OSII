# Tables and tabular extraction

An OSII table is a grounded, typed view of information that a person can
inspect now and an agent can use later. It is not a second database and it is
not a special dashboard widget for one processor. It is a standard artifact
with columns, rows, and provenance.

## Choose the right operation

<div class="osii-map" role="group" aria-label="Two ways to make a standard table in Processor API v1">
  <div class="om-flow">
    <div class="om-node om-data"><strong>One CSV</strong> Rows already exist in the file</div>
    <div class="om-arrow" aria-hidden="true"></div>
    <div class="om-node om-action"><strong>Extraction</strong> Recover those rows</div>
    <div class="om-arrow" aria-hidden="true"></div>
    <div class="om-node om-data"><strong>Source table</strong> File and row references <span class="om-path">File › Saved artifacts</span></div>
  </div>
  <div class="om-flow">
    <div class="om-node om-data"><strong>Three reports</strong> Recommendations appear in prose</div>
    <div class="om-arrow" aria-hidden="true"></div>
    <div class="om-node om-action"><strong>Enrichment</strong> Organize the advice into fields</div>
    <div class="om-arrow" aria-hidden="true"></div>
    <div class="om-node om-product"><strong>Derived table</strong> One row per report <span class="om-path">Collection › Saved results</span></div>
  </div>
</div>

Both outputs use the same table format. The first preserves source structure.
The second applies a new structure to the evidence. The
[five-operation example](five-operations.md) shows how a third table can
answer a new question by counting the reports that support each lesson.

| Starting point | OSII operation | Result |
| --- | --- | --- |
| One file has a recoverable table | Extractor | A source-derived table alongside canonical text and segments |
| One object needs a calculated or filtered table | Enricher | A rebuildable table artifact for that object |
| A folder, collection, or root needs rows combined across files | Enricher | A rebuildable scope table with row-level source references |

The distinction protects provenance. An extractor reports what one original
file contains. A table that combines several files is a new product over a
declared scope, so it is an enrichment.

## Build evidence from saved text

1. Open **Toolbox → Structured evidence** and choose a file, folder, collection
   or library. The tabular module runs locally without an AI connection.
2. Enter a role such as **Editor** or **Treasurer**. Clear the role to skip names.
   Use **Options** for labeled values, exact phrases or a different phrase limit.
3. Select **Run**. Check the tables under **Saved products**. A page link opens
   the original beside the cited text when page information is available.
4. Open [Compare fields](../reference/processor-api/analysis.md) for the same scope.

| Question | Table | Count values in | Also count distinct | Group by |
| --- | --- | --- | --- | --- |
| Who held the role? | People | Attribution | Person | Leave empty |
| Which phrases recur over time? | Recurring phrases | Recurring phrases | Document | Decade |
| How many files are represented? | Recurring phrases | Decade | Document | Leave empty |

**People** contains candidates. Check the **Credit** row first. Article edits,
other titles, announcements and uncertain readings have their own rows. Spelling
variants can split a person into two. OCR can miss a name altogether.

**Recurring phrases** ranks repeated words and adjacent pairs within each text
window. Pairs receive triple weight. The default keeps 25. A match means the
phrase made the shortlist. Ads, headings and place names can recur. For a
specific expression, enter it under **Exact phrases** to find its first match
in each window regardless of rank. **Field labels** reads explicit lines such
as `Agency: Transit`. Separate labels or phrases with commas.

Dates use the nearest four-digit year folder, then the first year in the
filename, otherwise **Undated**. A long document can span windows. Counts of
distinct documents prevent repeats within a group. Check the run for files
that lacked usable text.

## Find evidence by meaning

Use [Semantic evidence](../reference/processor-api/semantic-evidence.md)
when relevant passages may use different words. The embedding model scores
relevance and a chat model proposes findings. Inspect the matching quote
and **Coverage** before using **Compare fields** to count categories.
Both models are selected explicitly or through the configured defaults.

## Inspect a table

Filter rows, select a heading to sort and use **Columns** to choose fields.
**Copy CSV** includes all matching rows in sorted order and the visible columns.

`Source File` is hidden at first so wide tables are easier to scan. It remains
available from **Columns** whenever provenance is needed.

Open a file's **Saved artifacts** to see both source tables and tables derived
for that file. On a collection, open **⋯ → Saved results** to find its tables.
The input and method tell you how each table was made.

## What processors provide

A standard table provides a title, optional description, typed columns, rows,
and optional row provenance. The stable JSON is consumed by the dashboard now;
it is also the planned interface for agents to inspect a table, choose rows,
and follow rows back to source segments or character spans. Processor authors
should populate the narrowest provenance available and should not make an agent
depend on a processor-specific CSV format.

See [Standard enrichment artifact formats](../reference/processor-api/standard-artifacts.md)
for the field contract, or [Demonstrate tabular datasets](../tutorials/tabular-datasets.md)
for the CSV example.
