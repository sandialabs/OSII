# Five operations, from reports to findings

**Design proposal.** Three fictional field reports recommend two precautions.
Does either recommendation appear at **both agencies**? Select a source in the
evidence table to trace its contribution from the original passage to the brief.

<div class="osii-map" id="radio-review" role="group" aria-label="Proposed OSII architecture for three radio reports">
  <div class="om-key">
    <span class="om-data">Library data</span>
    <span class="om-product">Saved products</span>
    <span class="om-view">Views</span>
    <span class="om-action">Operations</span>
    <span class="om-infra">Infrastructure</span>
  </div>
  <div class="om-review">
    <div class="om-files om-data">
      <svg viewBox="0 0 66 48" width="58" height="43" aria-hidden="true" stroke-linejoin="round">
        <g transform="matrix(1 .23 -.5 .68 22 1)" stroke="var(--line)" fill="var(--paper)">
          <path d="M4 10H41V55H4Z M2 5H39V50H2Z M0 0H37V45H0Z"/>
          <path d="M5 8H23M5 13H31M5 18H27M5 29H30M5 34H24M5 39H28" fill="none"/>
          <rect x="4" y="21" width="29" height="5" fill="var(--data)" stroke="none"/>
        </g>
      </svg>
      <div><strong>Field reports · 3 files</strong> <span class="om-path">Library › Collections</span></div>
    </div>
    <div class="om-arrow om-start" aria-hidden="true"></div>
    <div class="om-op om-extract"><strong>Extraction</strong> Read each file and locate its text</div>
    <div class="om-arrow om-read" aria-hidden="true"></div>
    <section class="om-box om-data om-text">
      <div class="om-top"><strong>Document evidence</strong> <span class="om-path">Files › Extracted text</span></div>
      <div class="om-body" aria-live="polite" aria-atomic="true">
        <div data-passage="A"><strong>Report A · page 4</strong> <q>City Transit drivers used the new radios. We recommend testing radios before each shift.</q></div>
        <div data-passage="B"><strong>Report B · page 2</strong> <q>City Transit dispatchers used handheld radios. Test radios before each shift and carry spare batteries.</q></div>
        <div data-passage="C"><strong>Report C · page 6</strong> <q>Water Dept. field crews used radios on site. Our recommendation is to carry spare batteries.</q></div>
      </div>
    </section>
    <section class="om-box om-data om-fields">
      <div class="om-top"><strong>Radio review · v1</strong> <span class="om-path">Library › Field sets</span></div>
      <div class="om-body">
        <div><strong>User</strong> Role using the radio</div>
        <div><strong>Agency</strong> User’s organization</div>
        <div><strong>Lessons Learned</strong> Actions the report recommends</div>
      </div>
    </section>
    <div class="om-join" aria-hidden="true"><span class="om-arrow"></span></div>
    <div class="om-op om-enrich"><strong>Enrichment</strong> Fill the fields for each report</div>
    <div class="om-arrow om-fill" aria-hidden="true"></div>
    <section class="om-box om-product om-evidence">
      <div class="om-top"><strong>Evidence table · v1</strong> <span class="om-path">Field reports › Tables</span></div>
      <div class="om-records" role="table" aria-label="One row per report">
        <div role="row">
          <span role="columnheader">Source</span> <span role="columnheader">User</span> <span role="columnheader">Agency</span> <span role="columnheader">Lessons Learned</span>
        </div>
        <div role="row" data-source="A">
          <span role="cell" data-label="Source">A · p. 4</span>
          <span role="cell" data-label="User">Drivers</span>
          <span role="cell" data-label="Agency">City Transit</span>
          <span role="cell" data-label="Lessons Learned">Test radios before each shift.</span>
        </div>
        <div role="row" data-source="B">
          <span role="cell" data-label="Source">B · p. 2</span>
          <span role="cell" data-label="User">Dispatchers</span>
          <span role="cell" data-label="Agency">City Transit</span>
          <span role="cell" data-label="Lessons Learned"><span>Test radios before each shift.<br>Carry spare batteries.</span></span>
        </div>
        <div role="row" data-source="C">
          <span role="cell" data-label="Source">C · p. 6</span>
          <span role="cell" data-label="User">Field crews</span>
          <span role="cell" data-label="Agency">Water Dept.</span>
          <span role="cell" data-label="Lessons Learned">Carry spare batteries.</span>
        </div>
      </div>
    </section>
    <div class="om-arrow om-branch" aria-hidden="true"></div>
    <div class="om-op om-embed"><strong>Embedding</strong> Encode text as vectors</div>
    <div class="om-arrow om-encode" aria-hidden="true"></div>
    <section class="om-box om-infra om-index">
      <div class="om-top"><strong>Vector index</strong></div>
      <div class="om-body">
        <span>Core can rebuild the index from passages.</span>
        <span class="om-path">Search › By meaning</span>
        <div data-search="A"><q>When should drivers check their radios?</q> <span class="om-path">↳ Report A · p. 4</span></div>
        <div data-search="B"><q>What backup should dispatchers bring?</q> <span class="om-path">↳ Report B · p. 2</span></div>
        <div data-search="C"><q>What if a crew’s radio runs out of power?</q> <span class="om-path">↳ Report C · p. 6</span></div>
      </div>
    </section>
  </div>
  <div class="om-arrow" aria-hidden="true"></div>
  <div class="om-op"><strong>Analysis</strong> Count distinct reports and agencies for each lesson</div>
  <div class="om-arrow" aria-hidden="true"></div>
  <section class="om-box om-product">
    <div class="om-top"><strong>Reports and agencies per lesson · v1</strong> <span class="om-path">Field reports › Analyses</span></div>
    <div class="om-counts" role="table" aria-label="Findings calculated from evidence table version 1">
      <div role="row">
        <span role="columnheader">Lesson</span> <span role="columnheader">Reports</span> <span role="columnheader">Agencies</span>
      </div>
      <div role="row" data-support="AB">
        <span role="cell">Test radios before each shift</span>
        <span role="cell"><strong>2 of 3</strong> A, B</span> <span role="cell"><strong>1 of 2</strong> City Transit</span>
      </div>
      <div role="row" data-support="BC">
        <span role="cell">Carry spare batteries</span>
        <span role="cell"><strong>2 of 3</strong> B, C</span> <span role="cell"><strong>2 of 2</strong> City Transit, Water Dept.</span>
      </div>
    </div>
  </section>
  <div class="om-arrow" aria-hidden="true"></div>
  <div class="om-op"><strong>Synthesis</strong> Explain the findings and cite the reports</div>
  <div class="om-arrow" aria-hidden="true"></div>
  <section class="om-box om-product">
    <div class="om-top"><strong>Radio safety brief · v1</strong> <span class="om-path">Field reports › Briefs</span></div>
    <div class="om-body om-brief">Each lesson appears in two reports. Reports from both agencies recommend carrying spare batteries <span data-support="BC">[B, C]</span>. Only the City Transit reports recommend testing radios before every shift <span data-support="AB">[A, B]</span>.</div>
  </section>
  <div class="om-core"><strong>OSII Core</strong> preserves the field definitions, input versions and source links behind each result.</div>
</div>

## How to read the diagram

**Extraction** preserves the words and their location. **Enrichment** applies
the same field definitions to each report. Here, *User* means the role of the
person using the radio. Report B has one user and two lessons, so both lessons
stay in its single row.

**Analysis** changes the unit of comparison from a report to a lesson. Each
report counts once per lesson, even if it repeats the advice. Reports A and B
represent two different users at one agency. **Synthesis** explains why that
distinction matters and points back to the reports.

**Embedding** branches off at the extracted text. A search for “backup” can
find “spare batteries” even when the words differ. The counts use all three
reports in the saved table, independently of which passages a search returns.

## What would change in OSII?

[Processor API v1](../reference/processor-api/index.md) has four kinds.
An enricher can already calculate a table from a supplied set of documents.
**Analysis** names a fifth operation in this proposal. It can use the existing
enricher contract. The diagram shows three design choices and proposed places
to find the results in the [OSII library](architecture.md).

- **Reusable field sets.** A library stores the definitions once. Collections
  can share them while keeping their own values and products.
- **Versioned inputs.** Analysis reads evidence table v1. Synthesis reads the
  findings and their supporting evidence. Core supplies each compatible input
  and records its exact revision. A later correction can flag affected results
  for review while preserving the originals.
- **Traceable findings.** A reader can follow a claim in the brief to a count,
  then to the rows and source passages behind it. If a report omits a field,
  preserve the missing value and disclose gaps in coverage.

This example shows one route through the system. A [synthesizer](synthesis.md)
can also work directly from document text. A [saved table](tabular-extraction.md)
can be useful on its own or as the input to several different analyses.
