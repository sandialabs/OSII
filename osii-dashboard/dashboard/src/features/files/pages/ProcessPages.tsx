import { ToolHistory } from "../../../components/discovery/ToolHistory";
import { useState } from "react";
import { Alert, Button, LinearProgress, Stack, TextField, MenuItem, Typography } from "@mui/material";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { getToolCatalog, type ToolMethod } from "../../../api/tools";
import { createProcessingRun } from "../../../api/queue";
import type { ScopeDescribeRequest } from "../../../api/types";
import type { PickedFile } from "../../../components/discovery/LocationBrowser";
import { ScopePicker } from "../../../components/discovery/ScopePicker";
import { ToolTitle, ToolWorkspace } from "../../../components/workbench/ToolWorkspace";
import { ScopeWikis } from "./ReadWikisPage";
import { PageBreadcrumbs } from "../../../components/workbench/PageBreadcrumbs";
import { useObjectSynthesisJob } from "../../../hooks/useObjectSynthesisJob";
import { buildRunRoute, buildScopedRoute, READ_WIKIS_PATH, routeScope } from "../../../utils/routes";
import { FileSelectionPanel } from "../../queue/components/FileSelectionPanel";
import { useProcessingFlows } from "../../queue/components/ProcessingFlowSelect";
import { ScopeEnrichmentsPanel } from "../components/ScopeEnrichmentsPanel";
import { SuggestedMetadata } from "../components/SuggestedMetadata";
import { ToolActionPanel } from "../components/ToolActionPanel";

const scopeTypes = ["collection", "folder", "object", "root"] as const;
const toEmptyScope: Record<ScopeDescribeRequest["scope_type"], ScopeDescribeRequest> = {
  collection: { scope_type: "collection", collection_id: "" },
  folder: { scope_type: "folder", folder_id: "" },
  object: { scope_type: "object", file_id: "" },
  root: { scope_type: "root" },
};
const catalogQuery = { queryKey: ["tool-catalog"], queryFn: getToolCatalog, staleTime: 30_000 };

function ScopeProcess({ title, action, methods, methodId }: {
  title: string; action: string; methods: ToolMethod[]; methodId?: string;
}) {
  const wiki = action === "wiki.write";
  const metadata = action === "metadata.suggest";
  const analysis = methods[0]?.operation === "analysis";
  const table = methods[0]?.inputs?.includes("table");
  const matchingScopes = scopeTypes.filter(type => methods.some(method => method.scopes.includes(type)));
  const allowed = matchingScopes.length ? matchingScopes : metadata ? ["object" as const] : [...scopeTypes];
  const [search, setSearch] = useSearchParams();
  const selection = routeScope(search);
  const scope = selection && allowed.includes(selection.scope_type) ? selection : toEmptyScope[allowed[0]];
  const setSelection = (next: ScopeDescribeRequest) =>
    setSearch(new URLSearchParams(buildScopedRoute("", next)), { replace: true });
  const ready = scope.scope_type === "root" || Boolean(scope.scope_type === "object" ? scope.file_id
    : scope.scope_type === "collection" ? scope.collection_id : scope.folder_id);

  const result = wiki ? "Saved wikis" : metadata ? "Document metadata" : analysis ? "Saved findings"
    : methods[0]?.outputs?.includes("table") ? "Saved tables" : "Saved results";
  const empty = allowed.length > 1 ? "Choose a source to view results." : "Choose a " + ({ collection: "collection", folder: "folder", object: "document", root: "library" }[scope.scope_type]) + " to view results.";
  return <Stack spacing={1.5}>
    <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
      <ToolTitle title={title} icon={wiki ? "wiki" : analysis ? "insights" : metadata ? "report" : undefined}
        help={metadata ? "Suggest fields from this document’s extracted text. Check the evidence and edit individual values here. File properties stay unchanged."
          : wiki ? "Create an article from saved text. Open a saved wiki to read, edit or restore a version."
          : table ? "Select the saved table and columns to compare. The finding links back to the selected revision."
          : methods[0]?.description || "This processor uses saved text. Its results stay with the selected file, folder, collection or library."} />
      <ScopePicker value={scope} onChange={setSelection} allowedTypes={allowed} />
      <ToolHistory tool={wiki ? "wiki" : metadata ? "metadata" : "processor"} method={methodId} title={title} />
      {wiki && <Button sx={{ ml: "auto" }} component={Link} to={buildScopedRoute(READ_WIKIS_PATH, ready ? scope : undefined)}>Open Wikis</Button>}
    </Stack>
    <ToolWorkspace source={table ? "Table to analyze" : metadata ? "Document text" : "Source documents"} result={result} controls={<>
      {methods.length === 0 && <Alert severity="info" action={<Button component={Link} to="/services#processors-heading">Services</Button>}>
        Connect a {wiki ? "wiki" : "metadata"} processor to run this tool.
      </Alert>}
      {ready && methods.length > 0 && <ToolActionPanel key={JSON.stringify(scope)} scope={scope} action={action} methodId={methodId} compact />}
      {!ready && methods.length > 0 && <Button variant="contained" disabled>
        {wiki ? "Create wiki" : metadata ? "Suggest metadata" : analysis ? "Analyze" : methods[0].outputs?.includes("table") ? "Create table" : "Run"}
      </Button>}
    </>}>
      {metadata ? <SuggestedMetadata showFields fileId={ready && scope.scope_type === "object" ? scope.file_id : undefined} />
        : !ready ? <Typography variant="body2" color="text.secondary">{empty}</Typography>
        : wiki ? <ScopeWikis scope={scope} search={search} listOnly />
        : methodId && <ScopeEnrichmentsPanel embedded key={JSON.stringify([scope, search.get("file")])} scope={scope} showActions={false} openFile={search.get("file")}
          filter={product => product.family === "enrichment" && (product.tool ? product.tool === methodId : product.filename.endsWith(`--${methodId}.json`))} />}
    </ToolWorkspace>
  </Stack>;
}

function ScopeActionPage({ title, action }: { title: string; action: string }) {
  const catalog = useQuery(catalogQuery);
  if (catalog.isPending) return <LinearProgress aria-label="Loading processors" />;
  if (catalog.isError) return <Alert severity="error" action={<Button onClick={() => void catalog.refetch()}>Retry</Button>}>Could not load processors.</Alert>;
  return <ScopeProcess title={title} action={action}
    methods={catalog.data.methods.filter(method => method.execution === "scope" && method.action === action)} />;
}

export function CreateWikiPage() {
  return <ScopeActionPage title="Create a wiki" action="wiki.write" />;
}

export function SuggestMetadataPage() {
  return <ScopeActionPage title="Suggest metadata" action="metadata.suggest" />;
}

export function ScopeProcessorPage() {
  const { methodId } = useParams();
  const catalog = useQuery(catalogQuery);
  const method = catalog.data?.methods.find(item => item.execution === "scope" && item.id === methodId);
  return <Stack spacing={1.5}>
    <PageBreadcrumbs parents={[{ label: "Toolbox", to: "/tools" }]} current={method?.label ?? "Processor"} />
    {catalog.isPending ? <LinearProgress aria-label="Loading processor" />
      : catalog.isError ? <Alert severity="error" action={<Button onClick={() => void catalog.refetch()}>Retry</Button>}>Could not load the processor.</Alert>
      : method ? <ScopeProcess key={method.id} title={method.label} action={method.action} methods={[method]} methodId={method.id} />
      : <Alert severity="info" action={<Button component={Link} to="/services#processors-heading">Services</Button>}>This processor is unavailable.</Alert>}
  </Stack>;
}

export function ReadFilesPage() {
  const client = useQueryClient();
  const navigate = useNavigate();
  const [files, setFiles] = useState<PickedFile[]>([]);
  const job = useMutation({
    mutationFn: () => createProcessingRun({ queue_paths: files.map(file => file.path), include_subfolders: false,
      run_extraction: true, extract_mode: "missing", build_embeddings: false }),
    onSuccess: run => {
      void client.invalidateQueries({ queryKey: ["processing-runs"] });
      navigate(buildRunRoute(run.id));
    },
  });
  return <Stack spacing={2} sx={{ maxWidth: 900 }}>
    <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
      <ToolTitle title="Read files" icon="files" help="Queue extraction for files missing text. Existing text is kept. Open the run to check individual files." />
      <ToolHistory tool="read" />
    </Stack>
    <FileSelectionPanel files={files} onFiles={setFiles} />
    {job.error && <Alert severity="error">{job.error.message}</Alert>}
    <Button variant="contained" sx={{ alignSelf: "flex-start" }} disabled={!files.length || job.isPending} onClick={() => job.mutate()}>
      {job.isPending ? "Starting…" : files.length ? `Read ${files.length} ${files.length === 1 ? "file" : "files"}` : "Read files"}
    </Button>
  </Stack>;
}

export function SummarizeFilePage() {
  const navigate = useNavigate();
  const [search, setSearch] = useSearchParams();
  const scope = routeScope(search) ?? toEmptyScope.object;
  const [selected, setSelected] = useState("");
  const catalog = useQuery(catalogQuery);
  const flows = useProcessingFlows();
  const fileId = scope.scope_type === "object" ? scope.file_id : "";
  const methods = catalog.data?.methods.filter(item => item.action === "summary.write" && item.scopes.includes("object")) ?? [];
  const preferred = flows.data?.flows.find(flow => flow.id === "bundled")?.synthesizer_name;
  const method = methods.find(item => item.id === selected) ?? methods.find(item => item.id === preferred) ?? methods[0];
  const job = useObjectSynthesisJob(fileId);
  return <Stack spacing={2} sx={{ maxWidth: 900 }}>
    <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
      <ToolTitle title="Create a summary" icon="report" help="Summarize the selected file’s saved text. Follow progress in Queue and return here to inspect the summary." />
      <ScopePicker value={scope} onChange={next => setSearch(new URLSearchParams(buildScopedRoute("", next)))}
        allowedTypes={["object"]} />
      <ToolHistory tool="summary" />
    </Stack>
    <ToolWorkspace source="Document text" result="Saved summaries" controls={<>
      {catalog.isPending && <LinearProgress aria-label="Loading summarizers" />}
      {catalog.error && <Alert severity="error">{catalog.error.message}</Alert>}
      {catalog.isSuccess && !method && <Alert severity="info" action={<Button component={Link} to="/services#processors-heading">Services</Button>}>
        Connect a summarizer to run this tool.
      </Alert>}
      {method && <Stack spacing={1.5}>
        <TextField select size="small" label="Method" value={method.id} onChange={event => setSelected(event.target.value)} sx={{ minWidth: 230 }}>
          {methods.map(item => <MenuItem key={item.id} value={item.id}>{item.label}</MenuItem>)}
        </TextField>
        <Button variant="contained" disabled={!fileId || job.isPending || catalog.data?.permissions?.run === false}
          onClick={() => job.mutate({ synthesizer_name: method.id }, { onSuccess: run => navigate(buildRunRoute(run.run_id)) })}>
          {job.isPending ? "Starting…" : "Create summary"}
        </Button>
      </Stack>}
      {job.error && <Alert severity="error">{job.error.message}</Alert>}
    </>}>
      {fileId ? <ScopeEnrichmentsPanel key={fileId} embedded scope={scope} showActions={false} filter={product => product.family === "synthesis"} />
        : <Typography variant="body2" color="text.secondary">Choose a document to see its summaries.</Typography>}
    </ToolWorkspace>
  </Stack>;
}
