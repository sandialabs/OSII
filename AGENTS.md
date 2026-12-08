# OSII contributor guidance

- Keep changes focused and reviewable. Run the relevant checks and include the
  results and any rollout steps in the change summary. Maintainers review
  integration, release, and deployment changes.
- Increment the application version for every build or iteration handed to
  testers or published. Use the next SemVer patch for routine iterations.
  Keep the release's Python manifests, dashboard manifest, desktop manifest
  when present, and their lockfiles in sync. Use a higher prerelease number
  for successive signed beta builds.
- Develop shared Core and dashboard behavior on `main`, which also owns the
  local source workflow. `osii-server` owns hosted authentication, PostgreSQL,
  and deployment. `osii-standalone` owns Windows desktop packaging.
- Bring shared changes into delivery branches on a separate integration branch.
  Review focused commits and their prerequisites against the target branch.
  Keep platform-specific entry points and validate the target profile.
- Core owns canonical storage and RAG orchestration. The dashboard and MCP
  server use Core APIs. Reuse dashboard components across profiles and keep
  processors behind the public `osii.processor_sdk` contract.
- Give each page or view one defined scope and primary action. Use layout,
  headings, and controls to show the order. Use short, plain-language labels
  and put optional explanation behind a labeled question-mark button. Avoid
  nested drawers.
  Use the left menu or Toolbox to open tools. Keep related controls on one row
  when space permits.
- Treat vertical space as scarce. Combine titles and controls where practical,
  keep toolbars and rows compact, and give the working content the remaining
  viewport height. Keep contextual controls out of the way until needed.
- Use the shared library product names. Explain a tool's inputs and outputs where
  users need that information, and keep Toolbox tiles focused on purpose, scope,
  and readiness. File pages show saved products and their provenance. Give
  processing its own workspace. A tool that consumes original bytes must
  declare supported source types and check compatibility before running.
- Preserve source identity, stored records, and processing provenance. Keep
  credentials, library data, and generated outputs out of version control.
  Run intake tests with synthetic fixtures against an isolated library.
  Use Toolbox for frontend tools and processors for backend modules.
- Keep the source launcher working on macOS and Windows. OSII-local runs on
  loopback without user accounts. Keep local product revision history in the
  library's SQLite database. PostgreSQL is opt-in, and the inventory SQLite
  database has its own lifecycle.

See the [developer guide](docs/contributing/developer-guide.md) for architecture
and validation commands.
