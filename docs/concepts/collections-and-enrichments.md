# Collections and enrichments

A **library** has a single root folder or drive. Use a separate library for
each group of documents you want to analyze independently.

A **collection** within a library answers “Which documents belong together for this
question?” OSII saves their identities so you can search, chat or generate
products across the same selection without copying the original files.

OSII assigns each collection a color. Open the collection and choose
**Collection actions → Edit collection** to pick a swatch or custom color.
**Save** updates the collection card and heading. The library keeps its own color.

<div class="osii-map" role="group" aria-label="Two folders supply three documents to the Field reports collection. Its table retains links to each report.">
  <div class="om-flow">
    <div class="om-node om-data"><strong>Source folders</strong> Transit · A, B<br>Water · C</div>
    <div class="om-arrow" aria-hidden="true"></div>
    <div class="om-node om-data"><strong>Field reports</strong> Collection members<br>A · B · C</div>
    <div class="om-arrow" aria-hidden="true"></div>
    <div class="om-node om-product"><strong>Collection table</strong> Rows linked to the source reports <span class="om-path">Saved results</span></div>
  </div>
</div>

## A collection is more flexible than a folder

A folder is often a useful starting point: *the documents for Project Aurora* might arrive together under one folder. But a collection can also represent an intentional selection that the file tree cannot express:

- files selected from several folders;
- a one-off upload set;
- the whole configured source root at a particular Intake; or
- documents added later because they belong to the same question.

OSII stores collection membership by document identity. Moving an original file does not make its collection membership disappear; source-path rescan keeps OSII's source awareness current. Collections do not copy original files.

## Create one during Intake

In **Intake & Setup**, open **Choose files or folder → Choose subfolder** and select a folder within
the open library. Enter a name in **New collection name (optional)** to keep
those files together. Leave it blank to process files without creating a
collection. For files already in the library, use **Collection Builder**.

The collection is created when the run is queued. Each document is added as it finishes processing. This means an interrupted run, a paused run, or an individual processing error cannot leave a collection claiming documents that OSII did not successfully prepare. You can add or remove members later from the collection page.

## Collections make enrichments useful together

Open a collection to browse its files or ask a question about them.
The name above the title links to the whole library. The **Collection**
badge matches the color on the collection card. OSII assigns a color
automatically and keeps it when you rename the collection.
Choose **Wikis** to read articles. The **⋯** menu opens **Collection actions**.
Choose **Saved results** for tables and other artifacts, **Collection overview**
for topics and file types, or **Processing status** to check coverage and runs.

The collection owns the combined product.
If you add a fourth report, the existing table still describes the original
three. Rerun the method to include the new member. Deleting a saved wiki
leaves the collection members and their source files intact.

An enrichment creates a derived artifact from a scope. An object enrichment answers a question about one document; a folder, root, or collection enrichment can answer it across many documents. Tables are especially useful at that broader scope: each row can represent an object, a document section, or another discovered record, while every row can retain its source-file provenance.

Use a collection when the meaningful set of documents is defined by purpose rather than directory layout. For example, create a `Supplier contracts — renewal review` collection from contracts in Legal, invoices in Finance, and uploaded correspondence; then run a collection enrichment to produce a sortable renewal table.

In the dashboard table view, `Source File` is hidden at first to keep broad tables compact. It is always available from **Columns**, and copied CSV includes whichever columns are currently visible.

See [the radio review](five-operations.md) for an example of how
a collection table supports a separate analysis.
