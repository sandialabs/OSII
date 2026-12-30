# Reading order checks for Tesseract 1.2.0

This is the OSII processor version. The engine was Tesseract 5.5.5 with
English, automatic segmentation (PSM 3) and OSII's 200 dpi page renderer.
The new step can change order and separators. Missing words stay missing.

## When automatic ordering applies

The processor scales gaps by median word height. It separates spanning
headings and footers, then looks for two or three overlapping columns of
prose. Each needs at least two dense lines. Sparse label and number lists
stay in native order. For a ruled table, at least three horizontal and three
vertical lines must form one complete grid. A word crossing a divider stops
reconstruction. Cells read left to right, with wrapped lines kept together.
The result is searchable text. It does not encode merged cells or a table schema.

The initial 44-page development check caught four regressions on contact
lists and unruled tables. After tightening the column checks, 16 pages
improved and 28 tied. Those pages informed the rules and are excluded from
the independent check below. The seven earlier research pages are excluded too.

## Independent paired check

The 48 new pages comprised 24 generated pages with varied fonts, text and
spacing, plus 10 scans, eight tables and six receipt images from a separate
OCR test corpus. Each pair used **one identical TSV**. The synthetic cases
have exact reference text. Corpus labels and OCR quality vary. No research
documents ship with the processor.

Each error column shows the mean percentage for native → auto, with equal
weight per page. Recall was identical in both modes. Time is median ms/page
for the shared CLI call plus the respective parsing, ordering and emission
time. The delta is the median of the paired overheads, measured using ten
alternating runs per mode. Rendering, queueing and indexing are excluded.

| Layout | Pages | Character error % | Word error % | Word recall % | ms/page | Δ ms | Improved / tied / worse |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Two columns | 6 | 1.96 → 0 | 1.88 → 0 | 100 | 281.58 → 281.82 | +0.23 | 1 / 5 / 0 |
| Three columns | 6 | 1.01 → 0 | 0.72 → 0 | 100 | 355.73 → 356.12 | +0.40 | 3 / 3 / 0 |
| Ruled, wrapped cells | 6 | 16.18 → 0 | 15.78 → 0 | 100 | 197.52 → 197.61 | +0.08 | 6 / 0 / 0 |
| Unruled | 6 | 48.69 → 48.69 | 60.21 → 60.21 | 100 | 198.21 → 198.29 | +0.09 | 0 / 6 / 0 |
| Plain scans | 10 | 0.20 → 0.20 | 1.01 → 1.01 | 98.99 | 239.74 → 239.83 | +0.08 | 0 / 10 / 0 |
| Other tables | 8 | 17.51 → 17.51 | 25.43 → 25.43 | 89.03 | 111.63 → 111.66 | +0.03 | 0 / 8 / 0 |
| Receipts | 6 | 49.27 → 49.27 | 67.13 → 67.13 | 45.76 | 128.70 → 128.71 | +0.02 | 0 / 6 / 0 |
| **All** | **48** | **17.60 → 15.21** | **22.66 → 20.37** | **91.18** | **206.72 → 206.81** | **+0.08** | **10 / 38 / 0** |

For each page, normalize Unicode with NFKC and collapse whitespace. Divide
character and word edit distances by their respective reference lengths.
Count exact word occurrences shared with the reference, including repeated
words, for recall. Compare the sets of TSV row IDs, boxes, text and scores,
and verify each emitted span against the page text. All 5,088 word records
matched. Native text also matched the prior processor exactly.

These small samples support a conservative default. Unruled tables can still
interleave, and dense lists can resemble prose. Noisy scans can need a
different recognizer. Test a representative sample before reprocessing a
library. These measurements cover text order only. The dashboard browser test
separately checks literal search hits against a saved two-page scan.
