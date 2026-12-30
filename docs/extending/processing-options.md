# Processing options

Use **Processing options** to improve one result at a time on files already
in a local library. For example, after connecting a language model, choose
**Add AI topics**. OSII keeps the statistical keywords, asks for supporting
quotes and checks each quote against the saved text. The comparison shows
the old keywords when no earlier topics exist. A matching quote establishes
where the words occur. The topic itself is an interpretation.

**Review files** checks eligibility before sending content. **Try 5 first**
shows up to five eligible paths in catalog order. Review those files before
confirming. A hosted model can receive document content and incur charges.
Originals are required for extraction. OCR adds a text version and keeps
the existing primary text. Summary changes keep earlier revisions. Human
edits are protected even when **All eligible files** is selected.

In [Data Viewer](../reference/database-query.md), select matching documents
or open one file's Lineage. **Compare results** reopens a saved trial.
Follow the [provenance checklist](processor-provenance.md) when adding a method.

## Add a method

1. [Register a processor module](processor-modules.md) and implement a
   [Processor API](processor-development.md) handler. Declare a stable name,
   a version, a clear action as its display name and the accepted inputs.
2. For saved text, include `object` in `capabilities.scope_types`. A
   synthesizer declares `output_kinds=["summary"]`. An enricher declares
   exactly one kind and returns one matching standard artifact. Each request
   represents one file. Table-input methods and whole-scope wikis stay in
   their specialized tools.
3. An extractor declares `file_extensions` or `media_types`. OSII filters
   paths during review and checks the original and its identity at execution.
4. Declare model requirements such as `{"chat": "required"}`. Use the
   request's short-lived model context. The gateway owns credentials.
   Verify the processor in Services and try five disposable files before
   expanding the run.

See FileTopics and FileSummary in `osii-core/osii/processors/file_insights.py`
for examples. The file adapters in `osii-core/osii/domain/processing/file_methods.py`
discover compatible descriptors. A new processor with one of these contracts
requires no new menu item, queue handler or processor list. A new input or
storage contract needs an adapter and eligibility and preview rules in `osii-core/osii/domain/processing/file_products.py`.

## Review and recovery

The [API](../reference/api/index.md#processing-options-in-a-local-library)
freezes membership, settings and model destinations in a local SQLite plan.
Each review request checks at most 400 sidecars after membership capture.
A new review clears unqueued drafts older than a day. Membership stays fixed
after queuing, even when a collection changes. Each job checks the saved
input and previous result again. Changed files require a fresh review.

The worker in `osii-core/osii/domain/processing/options_worker.py`
checkpoints each file. Trial and remainder are separate runs. A failure
stays with its own run for retry. After a restart the worker checks existing
commit receipts and product history before invoking a processor again.
An interrupted provider call that produced no saved result may be repeated.

The panel retains comparison excerpts for the first five files of each
run. Open a file for its full products and revision history. Metadata uses
up to 16,000 leading and 8,000 trailing characters. Other saved-text jobs
reject inputs above one million characters. Individual providers can impose
lower limits.

Reuse ProcessingOptions in `osii-dashboard/dashboard/src/components/discovery/ProcessingOptions.tsx`
with a scope, selected file IDs or a folder. Run the
Core tests in `osii-core/tests/test_processing_options.py` and
browser tests in `osii-dashboard/dashboard/tests/test_processing_options_browser.py`
against temporary libraries.
