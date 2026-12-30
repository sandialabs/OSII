# Shared authoring and collections

Optional local PostgreSQL also composes these ports; see
[local storage](local-storage.md) for setup and explicit import. Preferred text
uses `TextAuthoring.get/save` with an expected revision. Both implementations
preserve extraction evidence and human edit history. PostgreSQL refreshes lexical
chunks on edit and invalidates embeddings; sidecars retain their existing
stale-index rebuild workflow. No authentication or filesystem mirror is introduced.

Core's `osii.domain.storage.authoring` defines two small interfaces:

- `ProductAuthoring`: read history, save a draft, and activate a revision.
- `CollectionStore`: list/get collections, create one, update its name or
  description, and replace its membership with a stale-write check.

They complement [shared reads](library-reads.md) and
[processing commits](processing-commits.md). Processors still return SDK output;
they do not edit the store. These interfaces do not select a backend, run models,
introduce authentication, or migrate a user's library.

## Saving and activating a product

`ProductRef` identifies a scope, an existing product filename, and its family
(`enrichment` or `synthesis`). Use logical local folder IDs or hosted
source-relative folder paths, as in the processing interfaces. Root uses
`ReadScope("root", "root")`. Filenames are backend locators, not portable IDs:
obtain them from the owning product list instead of translating a sidecar path
into a hosted filename.

```python
history = authoring.history(product)
draft = authoring.save(
    product,
    {**history.active.data, "markdown": "Human-reviewed description."},
    expected_revision=history.active_revision,
)
# The previously active product is still selected. Review the draft first.
chosen = authoring.activate(
    product, draft.revision_id, expected_revision=history.active_revision,
)
```

The composition supplies `authoring` and `product`. Saving returns a
`ProductRevision`; history is a `ProductHistory` with an active revision and all
earlier revisions. Revisions retain their data, input provenance, citations,
parent, and available attribution. Human changes are marked as needing grounding
review; old OCR geometry is not invented for new prose.

Activation appends a new human editorial event containing the chosen content.
It does not delete or rewrite the chosen revision. Generated processing results
remain candidates while a human revision is active. Both save and activation
check `expected_revision` and raise `AuthoringConflict` (a `FileExistsError`) if
the active revision changed. Multiple drafts may branch from the same active
revision; activation still requires a fresh active-revision check.

`save(..., activate=True)` is an explicit compatibility operation. Existing
Workbench product editors use it to retain their one-button save behavior.
They have **not** silently become a draft-only UI. Legacy product editing and
restore helpers now delegate to the shared adapters. Existing REST envelopes,
filenames, product histories, and editor controls remain compatible.

Edits preserve the product format. Standard tables, entity lists, graphs, and
wiki Markdown are schema-validated; this reuses existing editing capabilities,
not a new specialized editor. Existing document-metadata edits retain the human
method marker. Citation field shapes are not expanded just by saving. Existing
size limits remain: 5,000,000 serialized JSON characters for local products and
4,000,000 for hosted products; keep portable edits within the smaller limit.

## Storage guarantees

`SidecarProductAuthoring(root)` uses existing `.history` manifests. Legacy JSON,
text, and Markdown remain readable without a migration on lookup. On first edit,
the prior payload is retained as an imported revision. A draft commits history
only: it does not reformat or replace the active compatibility file. Activation
commits the history manifest before refreshing that file. Manifest-aware readers
remain authoritative if refreshing a compatibility file is interrupted.

`PostgresProductAuthoring(engine, actor_id=...)` uses existing `scope_products`
and `scope_revisions` tables. Revision insertion and activation are transactional;
row locks protect stale-write checks. No schema migration or sidecar fallback is
introduced. Hosted routes still enforce role, collection visibility, and input
reference checks before calling the adapter. Actor IDs supplied to Core are
attribution/filtering context, not authentication credentials or permission grants.

Both adapters preserve source text, extraction versions, and existing generated
outputs. A product edit does not automatically rebuild search, invoke a model,
or change the preferred document representation.

## Collection commands

`SidecarCollectionStore(root)` reads canonical `collection.toml` and membership
files rather than trusting the derived catalog. `PostgresCollectionStore(engine,
actor_id=..., visibility=...)` uses existing collection rows and filters private
records by the supplied owner context. Hosted authorization remains outside the
interface, including permission to change a shared collection.

```python
collection = collections.get(collection_id)
renamed = collections.update(
    collection_id, name="Reviewed experiments", expected_version=collection.version,
)
updated = collections.replace_members(
    collection_id, selected_file_ids, expected_version=renamed.version,
)
```

The version is an opaque token over current metadata and membership. A metadata
change invalidates an old membership token, and vice versa. Duplicate member IDs
are normalized. Commands never delete original files or document artifacts.
Membership changes make earlier scope-processing inputs stale without deleting
authored products. The caller decides which document IDs are valid for its
workflow; the hosted REST API retains its existing document/visibility checks.

Local commands retain unknown collection fields, colors, timestamps, and retained
member annotations. Hosted commands preserve ownership and visibility. Each
local command changes one canonical file atomically, then refreshes the derived
catalog; a catalog failure cannot roll back a completed canonical write. Metadata
and membership are deliberately separate commands, not a claimed multi-file
transaction. PostgreSQL performs each command in a transaction. Creation and
name uniqueness retain backend-specific rules; these are not account-management
or universal collection-identity operations.

Collection adapters are available to Core/Python callers. Legacy collection REST
handlers remain compatible; their authorization and envelope convergence is
incremental, not a new replacement API. Writers bypassing the interfaces and
independent filesystem editors are not covered by their locks. Shared deletion,
collection revision journals, and collection transfer are not implemented here.

## Deliberate remaining boundaries

Legacy `edited_text.json` segment overrides, whole-document text correction,
and extraction promotion remain unchanged. They are **not** silently imported
into product histories or claimed as shared document-text authoring. Unifying
those operations requires explicit representation identities, grounding, stale
index behavior, and a verified migration preserving existing overrides. Research
report revisions likewise retain their separate authoring workflow.

## Verification

Run the [isolated PostgreSQL setup](library-reads.md#verify-parity), then include
`osii-core/tests/test_library_authoring.py` with the shared read/commit tests.
The same cases exercise draft/activation, conflicts, original revision retention,
failed publication, typed products, collection versions, annotations, private
collection filtering, and scope invalidation. Hosted workflow tests separately
check the existing editors and permissions against migrated tables. Tests use
temporary sidecars and databases, never a user's documents or inventory.

## Reading and correcting a document

Open a file to read the original. Expand **File details** for the location,
dates, size, tags and document metadata. The **Original file** menu switches
to a saved text version, summary, keywords or collection membership. Choose
**Split view** to compare the original with text or another saved result.
Drag the divider or focus it and use the arrow keys. Small screens stack
the panes.

For a PDF, select the page counter to jump to a page. **OCR boxes** shows
recognized regions on a PDF or image. A search link can highlight a match
without showing every region. Use **OCR Workbench** in the Toolbox to edit
text or compare extractions. Reading a file does not start a processor.

The shared `DocumentWorkspace` presents the available views. Local and
hosted adapters supply the saved products and permissions. Hosted navigation
loads metadata first and fetches saved bodies on demand. Hosted inline previews
are limited to 4 MiB. Larger products remain available through their tools.

## Files display and collection creation

**Files** and **Document Q&A** are at the top of the Library menu. In **Files**,
switch between **Flat** for all processed files and **Tree** for their folder
hierarchy. Expand a folder with its arrow or open it by name. A single
top-level folder opens one level automatically in list views. The tree reads
the saved catalog in pages, so a disconnected source can still be browsed.
Opening an original requires access to the source. Existing `/browse` links
open Tree. **Scanned files** shows saved inventories when available.

For a one-off question, open a document and choose **Ask about this file**.
In **Files**, use **Select files** to compare documents from different folders.
In **Search**, **Ask about these results** uses the distinct files in the
displayed matches. A folder includes its subfolders. You can also start from
a Collection, a completed intake run or a scan.

In **Document Q&A**, open **Ask about** to see recent sources, search by name
or path, or browse folders. Check the path to distinguish copies. Choose
**Add another file** to keep the current file and compare it with others.
Reopen the picker to review or change the set. OSII keeps the selected file
IDs in the library so you can return to the same question without creating
a Collection. A one-off selection keeps its file membership as the library
grows. A folder or Collection uses its current members.

Choose **Quick answer** for selected passages or **Examine every file** to
review all saved text for a question. Preview the workload and approve
the destination before queuing. Follow the [Q&A workflow](../operations/runbook-development.md)
to pause and resume, check missing files and inspect cited passages.

**Flat** defaults to thumbnails and **Tree** to a list with sizes and dates.
Each also offers a compact list. Switching between Flat and Tree keeps your
display choice for each view. The gear opens library-wide display settings,
including the default for Flat. **Descriptive title** uses saved
metadata for tile labels with the filename as a fallback. List views show the
original filenames. Local preferences live in `state/file-display.json`.
PostgreSQL uses the library settings store.

Tiles retain visible PDF/image previews. Blank PDF pages and files without an
image preview use a miniature of saved text, with saved synthesis as a fallback.
Saved summaries appear on hover or keyboard focus. Preview reads are batched in
groups of at most 48, returning at most 1,200 text characters and 1,000 synthesis
characters per file; they do not invoke a processor or model.

Open **Collection Builder** from **Collections** or the **Toolbox**. From a
search, choose **Open in Collection Builder** to start with the documents in the
displayed matches selected. Use the file filter to refine the selection, or choose
**Show all files** to add more. Name the collection and choose **Save collection**,
or select an existing collection and choose **Add files**.

Folder membership includes files directly in each selected folder. Review the plan
when saving several folder collections at once. The builder loads every catalog
page before enabling saves, so paging the file list preserves the full selection.

**Topics** leads to the existing Topic Explorer to preview/draw a cluster and
save its selection. Folder collections use recorded paths; this does not claim
that folders are semantic topics or introduce an automatic topic classifier.
A document's **Saved data → Collections** opens the tool with that document
selected. Collection creation stays private by default on the server.

OSII package import is available in the local Collection Builder.

Starter topic suggestions and prompt-guided collection creation are documented in
[Suggested collections](collection-suggestions.md), including selection rules,
limits, caching, and the shared Core extension point.
