# Start OSII from source

## Host-Python development

Use this workflow to run OSII from source. Install uv and Node.js 22.18 or
newer. macOS/Linux also need make; Windows uses PowerShell. uv obtains Python
3.12 and manages `osii-env/`. Install native Tesseract if you need scanned-PDF
or image OCR. Normal text extraction, keyword search, and the UI need no model
or container runtime.

## First start in a corporate checkout

Copy `.env.example` to `.env` before startup when corporate certificate trust
or other custom settings are required. Preserve an existing `.env`. Install uv,
Node.js, and make (macOS/Linux) using your approved software sources; uv can
obtain the required Python 3.12 itself. Never commit credentials or certificates.

```bash
# macOS/Linux — copy once, preserve existing settings
test -f .env || cp .env.example .env
# Configure corporate certificate trust in .env as described below, then:
make dev
```

```powershell
# Windows PowerShell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Configure corporate certificate trust in .env as described below, then:
.\scripts\osii.ps1 dev
```

Python selection on Windows is automatic: the launcher checks `py -3.12`,
then lets uv find or download Python 3.12. You do not need to locate python.exe
manually. If corporate policy requires a particular installation, use:

```powershell
.\scripts\osii.ps1 dev -PythonVersion "C:/path/to/Python312/python.exe"
```

A failed Python download and a failed package download both use uv's trust
settings below. Startup checks FastAPI and worker imports before opening
the dashboard. Processing workers use the same Python interpreter through
watchfiles function targets, including on Windows; they do not resolve a bare
`python` command from PATH. If an import check fails, retain the startup log,
correct any installation error, and rerun the normal startup command.

### Configure corporate certificate trust once

Both startup commands read certificate settings from root `.env` **before the
first uv invocation**, including when Python 3.12 is not installed.
System certificate trust defaults to enabled on both Windows and macOS, even
without an env file. OS-installed corporate roots apply to Python downloads
and package downloads. Set `UV_SYSTEM_CERTS=false` to opt out; explicit
settings, including the legacy `UV_NATIVE_TLS`, are respected.
One `.env` template works across platforms; separate `.env.windows` and
`.env.mac` files are unnecessary. An IT-approved Python installation remains
an option when corporate policy blocks downloads. These values are
inherited by dependency installation and child services. Existing shell/CI
variables override `.env`; editing `.env` does not override a value already set
in the terminal. PowerShell restores its prior certificate environment after
the command exits, so the next invocation rereads changed settings.

Named profiles work the same way: `make dev ENV_FILE=.env.corporate` or
`.\scripts\osii.ps1 dev -EnvFile .env.corporate` reads certificate settings
from that selected file before uv starts. An explicitly selected missing file
is reported immediately, without attempting a Python download.

If IT has installed and trusted the corporate CA in the operating system's
certificate store, put this in `.env`:

```dotenv
UV_SYSTEM_CERTS=true
```

Alternatively, obtain a **PEM-encoded CA bundle** from IT and keep it outside
the checkout. Set its actual absolute path in `.env`:

```dotenv
SSL_CERT_FILE="/absolute/path/to/corporate-ca-bundle.crt"
REQUESTS_CA_BUNDLE="/absolute/path/to/corporate-ca-bundle.crt"
NODE_EXTRA_CA_CERTS="/absolute/path/to/corporate-ca-bundle.crt"
```

On Windows, use a path such as `"C:/corporate certificates/ca-bundle.crt"`.
Quote paths with spaces. These early settings accept literal, single-line
`KEY=value` entries, optional single/double quotes, and `#` comments. Use the
full path in each entry; shell expressions, `${...}` expansion, and `~`
expansion are not supported. Configuration is read as data, never executed.

`SSL_CERT_FILE` configures uv; `REQUESTS_CA_BUNDLE` configures Python requests;
`NODE_EXTRA_CA_CERTS` configures Node/npm. The loader also supports `SSL_CERT_DIR`,
`PIP_CERT`, and the legacy uv option `UV_NATIVE_TLS`. `OSII_CA_BUNDLE` is not a uv
trust setting. Custom `SSL_CERT_FILE`/`SSL_CERT_DIR` settings replace uv's default
trust source, including system trust: remove stale overrides when choosing
`UV_SYSTEM_CERTS=true`. A `.crt` extension does not establish the encoding;
PEM contains `-----BEGIN CERTIFICATE-----`, while binary DER needs to be exported
as PEM. The bundle must contain the CA chain needed for your network.
See [uv certificate configuration](https://docs.astral.sh/uv/concepts/authentication/certificates/).

Then run the normal startup command above. Package installation still requires
access to approved Python/npm registries and, when Python is missing, the
configured Python download source. This configures trust without bypassing
certificate verification. Optional processors can also have their own endpoint
and credential settings; configure those when selecting them for processing.

If uv still reports `Invalid peer certificate: UnknownIssuer`, check for an old
shell override, the correct CA chain/PEM encoding, and the approved proxy or
download mirror with IT. An unreadable or non-PEM `SSL_CERT_FILE` is reported
before uv starts. Fix the setting and rerun; no environment deletion is needed.

The default document folder is `osii-data/source/`. Set `OSII_SOURCE_DIR` to
an existing readable folder to use your own files. Quote paths containing
spaces and use forward slashes on Windows. Connect shared drives in Finder or
Explorer first. OSII never mounts the share or stores share credentials.
If the source folder is offline, OSII still opens the saved library. Reconnect
the share at the same path to open originals and run intake on those files.

Runtime data defaults to `osii-data/`, separately from original documents.
Configuration is in `osii-data/config/`. Preserve these directories and your
`.env` when updating the checkout.

On Windows, OSII can open long local and UNC source paths. Individual file
and folder names still need to fit the filesystem's limits. For the local
library, use a short runtime path such as `OSII_RUNTIME_DIR=C:/osii-data`.
If you need to move existing runtime data, stop OSII first and move the library
and queue database together. Saved selections still reference their original
file paths. If those paths also changed, select the moved files in a new run.

Sidecars are the default library store. [Optional local PostgreSQL](../reference/local-storage.md)
uses the same startup commands, but requires explicit schema initialization and
an explicit, non-destructive import to carry over existing sidecar data.

For the shared model endpoint set `OPENAI_BASE_URL`, `OSII_CHAT_MODEL`, and
`OSII_EMBEDDING_MODEL` if embeddings are available. Enter credentials in
**Intake & Setup → Advanced → Model connections** or inject `OPENAI_API_KEY`.
Existing saved model settings are retained.

In **Advanced**, open **Readiness** for all six steps, including completed
steps. **Model connections** checks endpoint status while open. Hover or focus
the status for details. Use **Test** for a small request to the selected
model. **Defaults** shows intake preferences and the active configuration files.
Use **Back to intake** to return to your draft. You can also go directly
from **Model connections** to **Services** and then to **Processing flows**.

## Start and check

Run `make dev` (Windows: `.\scripts\osii.ps1 dev`). This installs locked
Python dependencies and dashboard dependencies, then starts the application,
baseline processors, and enabled processor modules on the host. Module dependencies
are prepared once per project in that project's ignored `osii-env/`, separately
from Core. Later starts reuse those environments and npm dependencies.
Each Python service checks FastAPI and the Processor SDK in its own runtime
before starting. Operation-test diagnostics include that runtime’s executable,
package versions, and module paths. A passing Core import alone does not verify
a separately installed processor environment.

Modules include CSV extraction (`8097`), collection tables (`8098`), Readable
Wiki (`8099`), Concept/Entity Wiki (`8100`), and Banyan (`8101`). Bundled OCR
uses full-page Tesseract on `8080` and requires native Tesseract on the host.
To install region-based OCR with OpenCV, use the `osii-tesseract` module on
the `osii-processor-modules` branch. Nemotron and Wiki models require endpoint
configuration.

Set individual `OSII_ENABLE_BANYAN=false` or the other
`OSII_ENABLE_…` switches in `.env` to omit a module's dependencies and startup.
Switch names are derived from each manifest service ID; see the
[manifest contract](../extending/processor-modules.md). Restart the stack after changing
these flags. Banyan's implementation and launch configuration are both under
`osii-processor-modules/banyan/`; no separate host project is needed.

Set `OSII_START_PROCESSOR_MODULES=false` in `.env` for baseline-only startup. The same
setting works with `make dev`, `make demo`, and the PowerShell commands.
Controls in **Services** can start stopped tools on demand. Starting services
does not change saved processing routes, invoke models, or download model
weights. Select a tool and run processing explicitly; wiki enrichment requires
a configured chat connection. Ctrl+C stops all services owned by the launcher.

Open `http://localhost:5173` and check `http://localhost:8511/health`.
In Intake process one small text file, then search for its text. The API must
be healthy before the dashboard starts. Keep the terminal open and stop with
Ctrl+C. Logs are printed in that terminal with service names.

Use `make demo` (Windows: `.\\scripts\\osii.ps1 demo`) to install the small
example corpus and start the same application. Demo setup requires download
access; plain `make dev` does not download the demo corpus.

## If file selection takes too long

**Checking files** reads directory entries and file metadata. After 30 seconds
the browser offers **Retry file check**. Choose a smaller subfolder or select a
few files directly on a slow drive. Network calls already in progress may
outlive the browser timeout. The worker checks file contents during processing.

## If startup fails

- Confirm `uv --version`, `node --version`, and `npm --version` work.
- Read the first service error in the launch terminal. Correct corporate proxy,
  certificate, or registry configuration before retrying installation.
- If a port is occupied, stop the OSII terminal that owns it; do not start a
  second copy against the same runtime data. Default ports are documented in
  `.env.example`.
- If a configured source folder is unavailable, reconnect it before retrying.
- Without native Tesseract, use text-layer documents or install it for OCR.

Preview the process plan without launching services:
`uv run --no-project --python 3.12 python scripts/dev_stack.py --dry-run`.
On Windows use `.\scripts\osii.ps1 dev -DryRun`.

## Update source

Stop with Ctrl+C, save your own work, update your checkout, and run `make dev`
again. No image build, installer, or package publication is needed. Back up
runtime data before product changes that require a storage migration.

## Connect an optional tool or your own processor

processor module implementations remain under `osii-processor-modules/` and start automatically
unless opted out as described above. To deploy a tool independently or connect
your own processor, start its service using its source instructions, register
its base URL in **Services → Register a processor service**, then choose its
extraction/enrichment route. The host workflow does not start containers.
The former Tika adapter and managed Java runtime are archived on
`archive/tika-2026-11-19`; `main` does not prepare or start them.

## Developer checks

Run `make test` and `make docs`. Windows developers can run the same underlying
uv and npm commands listed in the Makefile. Native Windows execution still
needs verification on a Windows workstation.


## Choose startup and intake defaults

`.env.example` is a short startup template. Processing preferences belong in
**Intake & Setup → Advanced**. Copy it to an ignored
`.env` once, or keep several private files and select one at startup:

```bash
make dev ENV_FILE=.env.personal
```

```powershell
.\scripts\osii.ps1 dev -EnvFile .env.personal
```

The process environment wins over the selected file. Restart the launcher after
changing environment settings. Paths are checkout-relative; values are literal,
without shell variable interpolation. This selects a configuration file, not a
user account. OSII-local has no login.

Open a flow from **Intake & Setup → Advanced → Browse flows** or **Advanced intake → Edit
selected flow**. **Basic** reads native document text. **Intermediate** uses
page-by-page Tesseract for scans and images. **Advanced** tries Banyan for PDF
and image OCR, with native or Tesseract backup readers where applicable. Add
a compatible registered vision model reader to an image rule when available.

The flowchart shows allowed file types, the ordered readers, and the stages
that use saved text. The first matching file-type rule wins. Toggle the
Synthesizer, Enricher and Embedder independently. The Synthesizer summarizes.
An Enricher may analyze, enrich or create a wiki, depending on its declared
operation and action. The Embedder indexes text for search. Save the flow,
then use **Test sample** to check its processors on bundled inputs. **Results**
reopens the report, and **Copy report** includes full diagnostics. Changing the
flow, models, or processor settings invalidates the saved test result.

Under **Services → Processors**, open a processor’s settings. The processor descriptor supplies the processing settings.
Readers list accepted file types, and model-backed processors offer compatible
connected models. **Test** sends a small sample through the selected processor.
Installed modules can expose upstream settings. For Banyan, open its
processor page to enter the Nemotron endpoint, model, and API key. The key is
saved to the same private credentials file used by model connections. Use **?**
for the implementation or module manifest path.

### Process your library

Under **Add & Process**, open **Intake & Setup**. Check the library name and
root folder. Use **Change library** to open or create a separate library.
In **Simple**, use **Choose files or folder**. Select **Connect a model** and
choose **Chat & writing** or **AI-powered search**. Pick a saved connection
or a provider, find a model and choose **Save and test**. For keyword search
alone, clear **Use models**. Choose **Process**. The run report links to
**Browse saved files** when complete.

Use **Review library files** for a small library. For a large drive, start
with [a queued library scan](#scan-a-library-without-reading-file-contents).

Review includes subfolders. Expand the file count to preview names. **Refresh**
checks for changes. After a page reload, select **Review folder** to check
a restored draft when the drive is connected. On a large drive, open **Choose files or folder**
and choose **Choose subfolder** or **Choose files** to work in smaller batches. Folder review skips hidden entries
and symbolic links. A batch over 10,000 files or 1 GiB needs a smaller selection.
In **Advanced**, use **Enter folder path** in that menu to paste a path or
browse in OSII. Enter a collection name to group a subfolder's files, or leave it blank.

**Choose files** opens the system file picker. Hold Command on macOS or Ctrl
on Windows to select several documents. Use Shift for a range. Choose
**Add files** to include files from another subfolder. OSII keeps one entry
per path and shows any skipped files. Review the list, then choose **Process**
or **Queue**. A failed submission keeps the selection. Once the queue accepts
the run, Intake clears the list for the next group.

OSII reads originals in place. In **Advanced**, choose **Upload copies** to save
documents in storage managed by the open library. Individual selections
and uploads have limits of 50 MiB per file, 10,000 files
and 1 GiB total. When a system picker is unavailable, the OSII file browser
offers recent locations and a path field.

The standard flow reads a PDF's embedded text first and tries Tesseract if
the native reader cannot extract text. PNG, JPEG, and TIFF go directly to
Tesseract. OCR in OSII-local uses the installed native Tesseract program.
Office and plain-text documents use the native reader. Advanced intake offers
named OCR and custom flows.

With the default sidecar storage, Simple Intake saves basic file metadata for
other formats. Files shows the original's name, location, size, and detected
type. Those records have no extracted text, summaries or search vectors.
If a supported reader fails, Simple Intake keeps the file record and reports
the failure in the run. Processor modules can add format coverage independently.
The archived Tika adapter requires a Java runtime and its own validation.

In **Simple**, **Use models** starts checked. Connect and test one model to
start. **Chat & writing** enables summaries and **AI-powered search** enables
indexing. A changed model or key needs a new check. In **Advanced → Model connections**, select
**Use for search** to test a different saved model and switch just that role.
An unavailable secondary connection can stay configured.

Both modes share the library's draft. **Advanced → Automatic** keeps the
Simple controls. For custom processing, follow the numbered steps.

1. Choose the library and files.
2. Check your model connections.
3. Open **Check services**. This is the same Services page available in
   **Add & Process**. Register a reader or change a processor's model here.
   Use **Test** on the services you plan to use. A connected endpoint may
   still fail a sample. Tests can incur provider charges.
4. Select **Choose a flow** to browse saved flows. Choose **Use flow** to
   return to Intake with that flow selected. For a new file type, choose
   **New flow**, enter the extension, select a compatible reader and save.
   Use **Test sample** to check the saved flow's steps on bundled examples.
   **Results** shows individual checks and any readers that failed.
5. Under **Review & queue**, check the count, total size and flow, then
   queue the files. The Queue shows results for the actual files.

### Queue different folders and file types

1. Use **Queue → Queue library scan** for a snapshot of the library. **View inventory** opens
   the latest scan. Scanning leaves file contents unread.
2. In **Queue**, optionally select file rows first, then open **Build runs**.
   In Advanced intake the same button starts from your reviewed selection.
3. Add a folder or files and click **Choose processing**. Pick a saved flow
   or a one-time reader. For example, choose an experiment folder, select
   `.csv` and choose a one-time reader. Use **Split branch** to assign
   `.txt` notes from that folder to a saved flow. A one-time reader saves a
   separate extraction when primary text already exists.
4. Check the included files and **Outside all runs**. Resolve overlaps before
   submitting. Each branch creates its own run. If a later branch fails,
   accepted branches stay locked in the open builder. Follow results in **Queue**.

Open **Toolbox** for a single task. **Read files** extracts text, **Create a
summary** uses a file's saved text, and **Create a wiki** uses a chosen library
scope. Choose a scope, run the tool, and open **View run** for diagnostics.
Registered scope processors have their own entry or appear as methods in a
shared task such as wiki creation.

To enable AI-powered search for the existing library, select **Build index**
in **Intake & Setup → Advanced → Readiness** or open **Toolbox → Search index**. The page shows
saved-text coverage and the selected embedding model. It queues a full index
build from saved text using the bundled flow’s chunk sizes and opens **Queue**
for progress. Intake continues to embed only the files you queue there.

Open a collection and choose **⋯ → Processing status** to check how many
files have saved text, summaries, enrichments and a search index. Open a
recent run for details, or choose a flow to process the collection again.
You can keep saved text or reread originals while preserving extraction history.

**Queue** shows active and paused runs, then the latest result for each
target and process. Select a run count to see previous attempts, or choose
**History** for all runs. Icons identify files, folders, collections and the
library. Use **?** for the status symbols.

- Search names, paths, processors, statuses or run IDs. Choose a **Step**
  and **Needs attention** to find failures or blocked work at that step.
  Use the reset icon to restore the default view.
- Select a filename or failed status to open the run report. The browser's
  Back button restores your filters, sort and page.
- Choose **⋯** to inspect processors and start another step on the target.
  Run controls apply to the whole run. **Resume** continues paused work.
- To start over with a processing flow, select files across pages, choose
  **Requeue** and review the full paths. Uncheck files to leave them out.
  **New run** lets you choose a saved file or scope without finding a prior run.

**Run diagnostics** shows failures first, then timing, processors, models
and progress. For a batched analysis, check the document and batch counts
and how many files had no saved text. For Intake, search the file path
or select **Issues only**. Filters change the file list. Retry controls
always apply to the run and preserve completed work.

In Queue or the run file list, type a page number and press **Enter** to
jump ahead. Click **File** or **Status** in a local run to sort all matches.
**Back to queue** restores the filters, sort and page that opened the run.
**Review files for a new run** fetches only the paths that need attention.

**Run log** opens the newest 100 lines. Use **Older** to trace earlier events.
**View diagnostics** and **Copy run report** load the full report, including
saved log lines, paths and error details. Check it before sharing.
Open the linked result or visit Files or Collections to read generated
products. Use the OCR Workbench to correct a file's primary extracted text.

For very large libraries, scan first and process selected files in batches.
OSII saves each file's progress and each log line separately. After a worker
restart, check Queue for the resumed run. Use the failed stage's retry action
to keep successful results. Large selections, whole-run summaries and full
diagnostic reports still use memory proportional to the run size.

Before upgrading, stop the API and worker together and back up each library's
`state/jobs.sqlite3`. On first open OSII [upgrades the run history](../reference/retrieval-jobs.md#local-run-history)
automatically. Allow extra disk space for the transaction. Keep the backup
private and use it with the older code if you need to roll back.

### Scan a library without reading file contents

Choose **Queue → Queue library scan**, check the library folder and select
**Add to Queue**. The job waits for a worker and stays in Queue when you leave
the page. The worker walks subfolders, recording file names, paths, sizes
and dates. No model connection or document import is needed.

The scan stays visible above the Queue filters. Use **View scan** to inspect
progress and issues. If the drive disconnects, reconnect the same drive at
the same location and choose **Retry unfinished folders**. OSII checks the
source identity before continuing. **New scan** starts a separate snapshot.

Open **Browse** or **Analyze Library** and choose **Scanned files**. With
no processed documents, the newest saved scan opens first. You can work with
partial results while the scan continues.

1. Pick a snapshot. Search by name or path, select a folder or filter by type.
   In Analyze Library, click a bar to inspect the types using the most space.
   **Size** and **Modified** sort the list. A dash under **Created** means
   no creation date was available. These dates come from the filesystem.
2. Check up to 500 files. Filtering, paging and later discoveries leave your
   selection unchanged. **Review & queue** lets you remove files and choose
   a processing flow. The initial choice reads locally.
3. Choose **Queue files**. The worker checks the source folder and each
   selected file against the snapshot. If the folder or a file has changed,
   scan again and review the new results.
4. On the finished run, choose **Browse saved files** or **Ask documents**.
   **Flat** starts with thumbnails, even for mixed formats. **Tree** starts
   with a list. Use the icons above the files to change either layout.

- **Pause scan** and **Resume scan** keep completed folders. The worker may list an
  interrupted folder again. **Retry unfinished folders** revisits gaps, such
  as folders that need permission. A new scan creates a separate snapshot.
- The scan skips dot-prefixed names, links, junctions and nested filesystems.
  Every processing flow skips housekeeping files such as `Thumbs.db`,
  `desktop.ini`, `favicon.ico` and Office lock files. Ordinary drafts and
  archives stay visible.
  Counts reflect files observed during the walk. A scan of a changing share
  can report incomplete coverage.
- Results stay in local library storage even when the source disconnects.
  Allow local disk space for each snapshot. Protect this storage like the
  original directory listing since it includes filenames and paths.

The older discovery and staging workflow remains on
`archive/large-volume-discovery-2026-11-19`. Its data is separate.

### Global source exclusions

Core applies one policy before processing flows choose readers. Edit
`osii-core/osii/domain/source_exclusions.toml` in the source checkout to
change the case-insensitive names, prefixes and suffixes. Restart the API
and worker together after a change. Installed builds need the updated package.
The local catalog rebuilds from saved records when the policy changes.
Start a fresh scan for updated inventory totals. Historical runs, source
files and saved artifacts are preserved.

Core reserves configured storage and configuration folders, `.osii`
sidecars, package manifests and OSII sidecar archive names. Showing hidden
files or changing a flow cannot override these checks. Direct selections
of excluded files are rejected. An upload with a reserved name is rejected
before saving any of its files. Keep unpacked or renamed exports outside
the source tree. Metadata scans check paths without inspecting contents.

### Ask questions about a scan or documents

Open **Library → Document Q&A**. Use **Ask about** to choose one file,
several files, a folder, a Collection, the processed library or a scan.
The opening list and chart use saved data without contacting a model.
Check the file count, then choose a chat connection for questions.

- For a scan, try “Chart storage by file type” or “Prepare the five newest
  PDFs for processing.” Review the selection before queuing.
- For processed text, ask a specific question and follow the source links.
  **Quick answer** uses a sample. A missing match doesn't establish absence.
- For any question that needs full coverage, choose **Examine every file**
  (or **Examine entire file**), enter the full question and choose **Preview
  analysis**. Check the number of readable files, workload and model.
  The preview stays local. A remote analysis shares the question, filenames,
  full saved text and findings. Charges depend on the provider and retries.
  Choose **Start analysis in Queue** to approve. No extra processor or search
  index is needed once the text and chat connection are ready.
- Pause or resume in Q&A or Queue. Retry a failed run from its saved
  checkpoints. Queue also supports cancellation. OSII counts a file as
  examined only after every section has a validated response. Check
  **File coverage** for missing text and failures, and expand individual
  findings to open the source. Download the coverage CSV for a record
  of every file. For full coverage, read missing files and
  start a fresh analysis. A model can miss evidence even with complete
  text coverage. Scanned images need readable text first.
- For structured charts, use the chart button next to **Quick answer**.
  Try “Who has served as treasurer?” or “Which themes changed by decade?”
  Check the proposed subjects, file count and destination, then choose
  **Run analysis**.
  The Structured evidence processor must be running. Metadata scans have no text.
- Open **History** for saved questions and analyses across the active
  library, or return through a run in **Queue**. Select a bar
  or heatmap cell to inspect passages and open originals. **How this was
  counted** shows candidate coverage and theme terms. Compare fields counts
  distinct files. Dates come from year folders or filenames. Each decade's
  denominator includes all files with saved text, even those without matches.
- For charts, all saved text goes through local extraction. AI review uses candidate
  passages and, for themes, recurring phrases. A remote model may bill for
  multiple requests. Checkpointed groups can be reused on retry. OCR, ambiguous
  credits and vocabulary gaps can hide evidence. The earliest example found
  is a lead to verify in the original. The figures workflow looks for short
  English phrases linking a subject to a quantity and unit. It can miss
  tables, indirect references and numbers written as words.
- **Queued** means the analysis is waiting for a worker. Follow the running
  job link to check progress. **Worker unavailable** means OSII has no recent
  worker heartbeat. Once running, text batches and AI review groups have
  separate progress counts.
- For a failure, **Copy details** captures the stage and error. **View run**
  opens the logs and available controls. If OSII loses contact during submission,
  check **Queue** before submitting again. **Check again** refreshes status
  without starting another job.
- A remote connection requires confirmation before sending the question,
  recent conversation and selected results. Results may include filenames,
  folder labels and text excerpts. The conversation shows the latest 12
  exchanges per library, source and model. Older answers remain in this
  browser under **History**. Use the bin beside one question, or confirm
  **Clear conversation** to remove all exchanges for that source and model.
  Saved analyses remain available through their runs.

### Configuration

Configuration ownership:

| Location | Purpose |
| --- | --- |
| Root `.env` | Bootstrap paths, corporate trust, Python, application ports, global startup switches; optional deployment overrides |
| Module `processor-module.toml` | Identity, command, default port, capabilities, offline request schema, startup schema/defaults |
| Intake & Setup → Advanced → Model connections | Provider endpoints, model selection, replaceable credentials; saved in `models.toml` and private `secrets.env` |
| Intake & Setup → Advanced → Defaults | Intake preferences saved in `processors.toml` |
| Processor → Startup settings | Manifest-defined lifecycle options; restart the service after saving |

When `processors.toml` is absent, Core copies valid existing `tools.toml`
configuration atomically, then removes the migrated file. Existing `processors.toml`
always wins, even if invalid; parse errors are shown rather than falling back to
an older file. The `[tools]` registration table and legacy API/import names remain
compatible; only the filename changes. Routes, model bindings, request settings,
and unknown extension sections are retained. Legacy YAML/JSON import remains
supported. Avoid editing the old file after migration.

Existing private `.env` files are never rewritten. `OSII_INTAKE_PRESET`,
`OSII_INTAKE_CHUNK_SIZE`, `OSII_INTAKE_CHUNK_OVERLAP`,
`OSII_INTAKE_SYNTHESIZER`, and `OSII_INTAKE_ENRICHER` remain bootstrap defaults
until replaced in Advanced intake (or `[intake]` in `processors.toml`). Saved Intake fields
win over those old values; an explicit run payload wins over both. Legacy
`OSII_INTAKE_INCLUDE_PATTERNS`, `OSII_INTAKE_EXCLUDE_PATTERNS`,
`OSII_INTAKE_INCLUDE_SUBFOLDERS`, and `OSII_INTAKE_SHOW_HIDDEN` remain in
`GET /api/intake/defaults` for API callers; the explicit discovery/browser controls
own file selection in the current UI.

### Advanced startup overrides

You can still add these to an existing private env file; omitting them uses the
application/manifest defaults. Module additions need no root-template edit.

| Optional overrides | Default / effect |
| --- | --- |
| `OSII_SOURCE_KIND` | `auto`; `shared` labels a mounted source |
| `OSII_ROOT`, `UPLOAD_ORIGINALS_ROOT`, `OSII_INVENTORY_DB` | Derived local runtime paths; keep inventory outside source roots |
| `OSII_STORAGE_BACKEND`, `DATABASE_URL` | Sidecars by default; PostgreSQL requires explicit initialization, never an automatic migration |
| `OSII_ACTIVE_PROFILE` | `development` |
| `OSII_DEFAULT_EXTRACTOR`, `OSII_DEFAULT_ENRICHER` | Native text and statistics/keywords fallback; prefer saved flow routing and method choices |
| `OSII_PROCESSOR_MODULES_DIR`, `OSII_PROCESSORS` | Trusted manifest root and additional Processor API URLs |
| `OSII_ENABLE_<SERVICE_ID>` | `true`; `false` omits preparation, registration and startup |
| Manifest `port_env` | Module's adapter port override; otherwise the manifest's `port` |
| `OSII_LOCAL_EXTRACTOR_PORT`, `OSII_TESSERACT_PORT` | `8092`, `8080` |
| `OSII_LOCAL_SYNTHESIZER_PORT`, `OSII_EMBEDDINGS_PORT`, `OSII_LOCAL_ENRICHER_PORT` | `8093`, `8085`, `8094` |

For module startup fields, explicit environment values win over saved service
choices, then manifest defaults. Services shows the names of overriding variables
without revealing values. Restarting a module from Services rereads its saved
startup settings. Global enable/port overrides require restarting `make dev`.

For an OpenRouter or corporate OpenAI-compatible provider, set its API base URL,
exact chat and embedding model IDs, and credentials. Shared `OPENAI_BASE_URL`
and `OPENAI_API_KEY` are the simplest arrangement. Independent
`OSII_CHAT_BASE_URL` / `OSII_EMBEDDING_BASE_URL` use only their own capability's
key or key file; they deliberately never inherit the shared key. Use only one credential source per capability; leave an inline key blank when
using its key file. Test the connection in Intake & Setup before starting a paid intake.

Model environment values seed **new** `models.toml` files. Existing saved
selections are preserved. Use a separate `OSII_CONFIG_DIR` for each provider
profile, or change existing selections in Intake & Setup. `OSII_RUNTIME_DIR` controls the
library independently: switching provider configuration does not require moving
or deleting your documents. Changing embedding models requires rebuilding the
semantic index; vectors from different models must not be combined.

Private environment templates such as `.env.example.openrouter` are ignored by
Git and are not distributed with the repository. If you maintain one locally,
launch it with `make dev ENV_FILE=.env.example.openrouter`. For corporate transfer,
replace URLs, model IDs, credential locations, and source/runtime paths; keep
runtime databases on local disk. Do not copy provider secrets into committed files.

## Browse, library overview, and file metadata search

### Local libraries

Each library has one root, which can be a small folder or a mounted drive.
**My library** starts at the configured source folder. Use separate libraries
for groups of files you want to analyze independently.

Choose **Add & Process → Libraries → Add library**. Use **Browse…** or paste a
document folder, review the suggested name, pick an emoji and accent color,
then choose **Add and open**. Use the pencil beside any library to change its
name or appearance later. The header shows the open library's emoji and color.
The same folder
picker is available in **Browse → Add shortcut**. OSII-local uses the macOS
folder picker, the Windows dialog through Python's Tk support, or Zenity or
KDialog on Linux. If unavailable, OSII opens its own folder browser.

Opening a library takes you to **Intake & Setup**. Registration does not scan
the folder. [Review the files](#process-your-library) when you are ready.
The header shows the open library and links back to the switcher.

The original library keeps its existing files and collections. Each additional
library has a separate local catalog, sidecars, uploads, search index, collections,
history and queue. Connections are shared. Pause active and waiting runs before
switching. Reopen the same library to resume. The selection applies to all tabs
and survives a restart. An offline folder can still be opened to use saved text.
Reading an original requires the folder to be accessible.

**Browse → Saved folders** filters the current library. **Add shortcut** saves
a path without processing files. **Shortcut options** renames or removes the
shortcut. **All folders** shows the entire tree. Collections can group files
from multiple folders within that library.

### Search, Chat and Reports

Start with **Search** for passages, **Chat** for a question or **Create a
Report** for an editable draft. Choose a collection to narrow the evidence.
Select **History** to reopen a saved result, pin it or remove it. The first
four pins appear on the tool’s start screen. Pin short searches to suggest
follow-up questions about the library. Opening saved work makes no model call.
Run the search again to check for newer evidence.

**Hybrid** search combines keyword and embedding matches. For a historical
archive, try a phrase in quotes or include a month and year. From a new chat,
ask how many files are indexed, when a quoted phrase first appeared, or how
themes changed across decades. The **Index analysis** label means Core checked
indexed passages directly. Dates come from paths and can be approximate.
Counts describe matching files. Alternate formats, duplicate editions, OCR
errors and recurring office notices can skew comparisons. Use a collection
with one copy per issue to refine the analysis.

Open a citation to check the page or excerpt. Reports sample evidence. A
passage link identifies the text used, but a model can still misread it.
If a new local draft lacks usable citations, OSII can show source notes.
An unsuccessful revision leaves the previous draft intact. Download the
report to include evidence notes and links to the local originals.

### Checking services

Open **Services** in the sidebar or **Check services** for a Queue row to filter
processors by scope and file format. Look under **Synthesizers** for
**Summarize** and **Enrichers** for **Create wiki**. Queue offers these actions
separately and tracks both in the **Synthesis** column.

Connected means the endpoint responded.
Use **Test** to run a sample operation or a small model request. No original
documents are sent. A model test can incur provider charges. Check the reported
test format. A successful sample does not guarantee access to a particular
original. Use **Copy details** on a failure or the gear to adjust settings.

**Analyze Library** shows the configured source folder and the recorded folders
that contain library files. Open a location to browse its saved entries. Group
saved metadata by author, agency, document type, date, or title, and filter the
values by name. Counts show how many files have a value. A single note flags
when the displayed group includes AI-inferred values. Select a value to see
counts for edits, embedded file properties, and inferences, with the processor
named when it was recorded.

In a local sidecar library, select **Review AI** for the current field or
select a value to see its files. The model saved with a result can differ
from its processor name. Some older fields record only the processor.
Filter by **Previous model or processor** or **No source quote**.
A missing quote calls for inspection. It does not establish an error.

Select individual files or **Select page** (up to 100), choose **Rerun with**,
then **Queue metadata**. This sends saved text to the selected chat connection.
Choose an approved local connection for offline work. The processor refreshes
all suggested fields, using up to 16,000 characters from the start and 8,000
from the end. Reviewed metadata records stay locked. File properties still
take priority. Each file gets a separate run in **Queue**. Retry failures
individually. No original, OCR, summary or embedding needs to be rebuilt.

To infer metadata for one file, open **Toolbox → Suggest metadata**. The default
**Suggest document metadata** processor (`core.document-metadata`) reads the
file's saved text. Model-backed synthesis can also infer metadata while
generating a summary. [Document metadata contract](../reference/api/resource-model.md#document-metadata)

For document summaries, check run warnings for a missing body, repeated
passages or years absent from the filename and extracted text. A short model
refusal fails synthesis so the stage can be retried. These checks cannot
verify every detail. Compare important claims with the original, then save
corrections in the file’s summary editor. History keeps the earlier version.
An inferred title that repeats OSII’s instructions is suppressed on display
unless supported by the recorded evidence. Reviewed titles take priority.

Document type describes the genre, such as a report, memo, or article.
Document type counts ignore capitalization. Embedded title and author are
recorded by the native reader for PDF and supported Office files on extraction.
Previously extracted files can show these properties once a reader has saved
them. Document dates come from saved metadata. The filesystem timeline shows
creation and modification times.

Use **Search metadata**
in Files to open the drawer and combine filename/path words, file format, size,
modification date, extracted-text availability, summaries, and enrichments.
Filters apply to recorded metadata for the files in the local library; they do
not read original contents or call a model. Missing size/date metadata is excluded
only when that field is constrained. Modification-date filters include both
boundary days in UTC. Clear filters to restore the complete Files grid.

For names and sizes of source files that have not been ingested, use **File
inventory** and its metadata scan. Content and semantic retrieval remain in
**Search**.
