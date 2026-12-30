# Files and processing tools

Open **Files** to inspect one library record. The original, saved text,
summary and derived products answer different questions. Check the active
text version before investigating a surprising result.

## Reading originals

Scroll to see more files. In a folder tree, each expanded folder loads its
own pages. Flat view uses the scope summaries for library-wide sorting and
filtering, then loads previews in groups. Queue and run tables keep up to
three pages of rows on screen. Use the page number to jump further.

- **PDF** opens in a continuous reader. Select the page number to jump.
- **Word and PowerPoint** show a scrolling reading view for DOCX and PPTX.
  It preserves paragraphs, tables and embedded raster images. Use the
  original for exact layout, drawings, charts and animations.
- **CSV and TSV** use the first row as headings. Click a heading to sort
  loaded rows. Filter them or choose **Search remaining rows** to read
  through the rest of the file. Row numbers follow the source order.

These previews read the original in your browser. They need access to the
file and do not run a processor or send the contents to a model.

## Processing tools

- **Read files** queues extraction for missing text, not replacement of
  existing text. Try one NIST PDF, follow Queue and inspect its text.
- **Create a summary** uses one file's saved text. An excerpt copies the
  opening; model synthesis interprets passages and can suggest metadata.
  Compare the conclusion with the original, not just the generated title.
- **Suggest metadata** needs one saved text and a chat model. It uses up
  to 16,000 characters from the start and 8,000 from the end, not a prior
  summary. Review the six fields, qualifiers and quotes against the cover.
  A descriptive label can differ from the actual title. [Exact prompt behavior](../../../../../osii-core/services/model-provider-bridge/README.md).
- **Wikis → Create a wiki** makes one product for the chosen scope. Choose
  a narrative page or a page with concepts and entities. Both use chat.
  Reopen it in Wikis and check the citations. [Compare the two methods](../../../../../osii-processor-modules/llm-wiki-enrichers/README.md).

[Toolbox](pages/ToolsPage.tsx) also builds cards from registered processors.
For text patterns and table analysis, see [Core methods](../../../../../osii-core/osii/enrichment/README.md).
For OCR versions see [OCR Workbench](../ocr/README.md).
