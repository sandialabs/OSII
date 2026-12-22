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
    <div class="om-node om-product"><strong>Derived table</strong> One row per report <span class="om-path">Collection › Other products</span></div>
  </div>
</div>

Both outputs use the same table format. The first preserves source structure.
The second applies a new structure to the evidence. The
[five-operation proposal](five-operations.md) shows how a third table can
answer a new question by counting the reports that support each lesson.

| Starting point | OSII operation | Result |
| --- | --- | --- |
| One file has a recoverable table | Extractor | A source-derived table alongside canonical text and segments |
| One object needs a calculated or filtered table | Enricher | A rebuildable table artifact for that object |
| A folder, collection, or root needs rows combined across files | Enricher | A rebuildable scope table with row-level source references |

The distinction protects provenance. An extractor reports what one original
file contains. A table that combines several files is a new product over a
declared scope, so it is an enrichment.

## What people can do

OSII renders every standard table in the same small, predictable view:

- scroll rows in place;
- sort by a column; and
- choose visible columns with **Columns**; and
- use **Copy CSV** to copy the currently displayed row order and columns.

`Source File` is hidden at first so wide tables are easier to scan. It remains
available from **Columns** whenever provenance is needed.

Open a file's **Saved artifacts** to see both source tables and tables derived
for that file. On a collection, open **Other products** to find its tables.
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
