# OSII

OSII turns documents and datasets into a library you can browse, search, and ask
questions about. It keeps originals intact and links results to their evidence.
Basic text extraction and keyword search work offline.

- **Use OSII on Windows.** Download the installer from [GitHub Releases](https://github.com/sandialabs/OSII/releases).
  Windows packaging lives on [`osii-standalone`](https://github.com/sandialabs/OSII/tree/osii-standalone).
- **Develop OSII.** Use `main` for the shared Python Core, React dashboard, and
  local source workflow described below.
- **Run a shared library.** Use [`osii-server`](https://github.com/sandialabs/OSII/tree/osii-server)
  for the hosted app with accounts and PostgreSQL.

**Want to see one tool in action?** Try the [one-cell Python demo or a separate sample library](scripts/demo-data/README.md).

## Run from source

Install uv and Node.js 22.18+. Copy `.env.example` to `.env` and set
`OSII_SOURCE_DIR` to an existing document folder. Run `make dev` on macOS or
Linux, or `.\scripts\osii.ps1 dev` in Windows PowerShell. Open the dashboard at
`http://localhost:5173`. Under **Add & Process**, open **Intake & Setup**.
In **Simple**, choose **Choose files or folder**, then **Connect a model**.
Select **Chat & writing** or **AI-powered search**. One model is enough.
For text and keyword search alone, clear **Use models**. Choose **Process**.

For a large or intermittent drive, use **Queue → Queue library scan**. You
can leave the page while the worker records names, sizes and dates. After a
disconnect, reconnect the drive and choose **Retry unfinished folders**.
Open **Advanced** in Intake for model connections, flows, readiness and defaults.

Each library has one root folder or drive. Use **Libraries** to open a
separate library for documents you want to analyze separately. Use
**Collections** to group related files within the open library. Check readers
and connections in **Services** and follow processing in **Queue**.

See the [development guide](docs/operations/runbook-development.md) for setup,
[architecture](docs/concepts/architecture.md) for the design, the
[processor guide](docs/extending/index.md) to add a method, and the
[frontend guide](docs/extending/frontend-tools.md) to add a Toolbox item.

Open [Data Viewer](docs/reference/database-query.md) in the Toolbox to inspect
records or run read-only SQL on SQLite or PostgreSQL.
