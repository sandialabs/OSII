# OSII Dashboard

**Browse, search, view, and chat with your documents through OSII.**

Start from the repository root with `make dev` or `.\scripts\osii.ps1 dev`.
Open <http://localhost:5173>. Try a [separate demo library](../scripts/demo-data/README.md)
before working on real files. The dashboard asks Core to run processors;
it does not extract or index files in the browser.

## Toolbox guide

Choose a question. Each link opens the README beside the relevant tool.

| What do I want to do? | Start here |
| --- | --- |
| Choose documents, scan a drive or monitor a run | [Intake & Setup and Queue](dashboard/src/features/queue/README.md) |
| Switch libraries, inspect metadata or build a search index | [Libraries, Analyze Library and Search index](dashboard/src/features/library/README.md) |
| Read a file, summarize it, suggest metadata or create a wiki | [Files and processing tools](dashboard/src/features/files/README.md) |
| Compare a scan with its transcription | [OCR Workbench](dashboard/src/features/ocr/README.md) |
| Find a passage or ask about it | [Search](dashboard/src/features/search/README.md) or [Chat](dashboard/src/features/chat/README.md) |
| Inspect evidence, counts and charts alongside an answer | [Document Q&A](dashboard/src/features/ask/README.md) |
| Group files manually or by similarity | [Collection Builder](dashboard/src/features/collections/README.md) or [Explore Topics](dashboard/src/features/topics/README.md) |
| Plan, check and download a cited draft | [Create a Report](dashboard/src/features/research/README.md) |
| Find terms, names and phrases, or count table values | [Core tools](../osii-core/osii/enrichment/README.md) |
| Extract CSV rows, match evidence or use an optional model | [Processor modules](../osii-processor-modules/README.md) |
| Check a processor or inspect records with read-only SQL | [Services and Data Viewer](dashboard/src/features/admin/README.md) |

**Before using AI:** check which connection will receive your data. Native
text, full-page Tesseract, keyword search and the Core counting tools work
without a chat model. Search history, conversations and report drafts may
be kept in the browser; use a separate browser profile for shared demos.

---

## Browsing folders and collection products

**Browse** shows only the current folder's contents. Use the breadcrumbs to go
up, click a folder to go down, and switch **List / Icons** without changing the
scope. The view choice stays in the URL when navigating folders or reloading.
Filtering matches names in this folder, not the whole library; use **Search**
for cross-folder retrieval. Up to 48 items display at first; **Show more** loads
the next group. Folder synthesis/details are collapsed separately.

Collection pages put documents first. **Enrichments** starts closed even when
a wiki already exists. Open **Wiki** or **Other enrichments** inside the drawer
when needed; **Close enrichments** hides them without deleting stored artifacts.
**Delete saved wiki** provides a separate confirmation and removes only that
derived wiki and its metadata, never documents or originals.
Generation uses the collection's extracted documents together to create a
collection-level result, not a separate result on every member. Adding documents
does not regenerate an existing product automatically; rerun its generation
action when you want it updated. Keyword-based suggestions remain available in
collection-scoped Search and Chat.

Run `npm test` and `npm run build` from `osii-dashboard/dashboard` to check these
changes. Tests use Node's built-in runner (Node 22.6+); no test dependency is
installed. With `make dev` / `.\scripts\osii.ps1 dev`, refresh the browser;
packaged deployments require rebuilding the dashboard image.

## How it works

OSII Dashboard is a standalone frontend application. It does not ingest or index files by itself. Instead, it connects to an existing OSII-compatible backend API that provides:

- document metadata
- folder and tree traversal
- search endpoints
- source document access
- collection APIs

In development, the dashboard typically runs on:

```text
http://localhost:5173
```

and talks to an OSII backend running on:

```text
http://localhost:8511
```

---

## Stack

This repo currently uses:

- React for the UI
- TypeScript for type safety
- Vite for local development and bundling
- Refine for app structure, routing, and resource-oriented workflows
- Material UI (MUI) for layout and components
- TanStack Query for API data fetching and caching

The app is organized as a document workbench:

- a left-hand navigation pane for app navigation and folder scope
- a main pane for browsing, searching, and viewing documents
- a right-hand contextual pane for scope, metadata, and future chat functionality

---

## Repository layout

```text
.
├─ src/
│  ├─ app/          # app shell, layout, providers, theme
│  ├─ api/          # API client, types, adapters
│  ├─ pages/        # custom pages like Home and Search
│  ├─ resources/    # Refine resource pages such as documents, collections, folders
│  ├─ hooks/        # data hooks
│  └─ utils/        # small helpers
├─ index.html
├─ package.json
├─ vite.config.ts
├─ tsconfig.json
└─ tsconfig.app.json
```

---

## Prerequisites

Before starting the dashboard, make sure you have:

- Node.js 18 or newer recommended
- npm available in your shell
- an OSII backend API running locally

The backend should already expose the dashboard-facing endpoints used by this UI.

---

## Quick start

For the normal repository workflow, run `make dev` on macOS/Linux or
`.\scripts\osii.ps1 dev` on Windows from the repository root, then open
<http://localhost:5173>. Use **Intake** for the first run; open **Setup** when
you need a model connection or a different processing rule. Bundled model-free
methods keep basic work available without AI.

The commands below are only for running this frontend independently against an
already-running OSII backend.

### 1. Start the OSII backend

Make sure your backend API is running, typically at:

```text
http://localhost:8511
```

You can test that quickly in a browser or with PowerShell:

```powershell
Invoke-WebRequest http://localhost:8511/api/dashboard/root
```

### 2. Install dependencies

From the dashboard repo root:

```powershell
npm install
```

### 3. Start the dashboard

```powershell
npm run dev
```

Vite should print a local development URL, usually:

```text
http://localhost:5173
```

Open that URL in your browser.

---

## Development notes

For the frontend architecture review and a step-by-step extension guide, see
[Extend the Workbench frontend](../docs/extending/frontend-tools.md). A single
typed registry drives tool routes and sidebar entries; each tool loads on
demand behind its own loading/error boundary. Topic explorer uses existing
embeddings and shows guidance when the selected model has no complete index.

### API proxy

In local development, Vite is configured to proxy API requests to the backend at `http://localhost:8511`.

That means the frontend can call paths like:

```text
/api/dashboard/root
```

without hard-coding the backend URL into most requests.

### Data volume

This frontend does not read directly from the local filesystem. Document and source access should always go through the backend API.

If this repo includes a `data_volume` symlink or mount point, that is for local environment consistency and future container deployment, not for direct browser access.

### Type checking

To run a TypeScript check:

```powershell
npx tsc -p tsconfig.app.json --noEmit
```

---

## Common commands

Install dependencies:

```powershell
npm install
```

Start the dev server:

```powershell
npm run dev
```

Build for production:

```powershell
npm run build
```

Preview the production build locally:

```powershell
npm run preview
```

---

## Current status

This dashboard currently provides a working MVP-style structure with:

- a Refine-based app shell
- document browsing
- search
- document detail views
- collection management
- folder navigation through a lazy tree

The UX is still evolving. Near-term improvements may include denser document browsing, richer contextual side panels, client-side PDF thumbnails, and future chat workflows.

---

## Troubleshooting

### The page is blank

Open browser developer tools and check the Console for runtime errors.

Also verify that the backend is running and that the expected dashboard endpoints respond.

### API requests fail

Confirm the OSII backend is available at:

```text
http://localhost:8511
```

and that Vite proxy settings in `vite.config.ts` are correct.

### PDF thumbnails do not appear

Thumbnails are rendered in the browser from the original PDF; they are not
created by Intake, Tesseract, or another backend processor. First hard-refresh
the page (<kbd>Command</kbd>+<kbd>Shift</kbd>+<kbd>R</kbd> on macOS or
<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>R</kbd> on Windows). If one PDF still has
no preview, open `/api/objects/<file-id>/source` through the dashboard address.
A missing response means the original file is no longer available at the
source path recorded by OSII; put the original back at that path or intake it
from its new location.

### Dependency issues

If installs seem broken, from the repo root you can remove local install artifacts and reinstall:

```powershell
Remove-Item -Recurse -Force node_modules
Remove-Item -Force package-lock.json
npm install
```
