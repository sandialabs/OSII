import { ProcessingOptions } from "../../../components/discovery/ProcessingOptions";
import { useEffect, useState } from "react";
import { Alert, Box, Button, LinearProgress, Stack, Typography } from "@mui/material";
import TerminalOutlined from "@mui/icons-material/TerminalOutlined";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useParams } from "react-router-dom";
import { ApiError } from "../../../api/client";
import { controlProcessingRun, inspectRun, type InspectionFilter, type QueueControl, type RunInspection } from "../../../api/queue";
import { AskSources } from "../../../components/discovery/AskSources";
import { questionSource, scopeKey } from "../../../components/discovery/sources";
import { PageBreadcrumbs } from "../../../components/workbench/PageBreadcrumbs";
import { enricherLabels, processingStatus, runStatusLabel } from "../../../domain/processingRun";
import { isActiveRun } from "../../../domain/workflow";
import { QUEUE_ACTIVITY_PATH, wikiRunRoute } from "../../../utils/routes";
import { analysisLink } from "../../ask/api";
import { ScanInventory } from "../components/ScanInventory";
import { RunFiles } from "../components/RunFiles";
import { ReportActions, RunIssues, RunLog } from "../components/RunDiagnostics";
import { ReviewRunFiles } from "../components/ReviewRunFiles";
import { stageTitles } from "../components/QueueStatus";

const initialFilter = { offset: 0, issue_offset: 0, query: "", failed_only: false };
const timestamp = (value: string) => new Date(value).toLocaleString();

function RunFacts({ data }: { data: RunInspection }) {
  const { run, processors, stage_counts: counts } = data;
  const batch = run.batch_progress;
  const duration = run.finished_at && run.started_at
    ? Math.max(0, Math.round((Date.parse(run.finished_at) - Date.parse(run.started_at)) / 1000)) : null;
  const models = Object.entries(run.model_targets ?? {});
  const scope = run.scope?.scope_type;
  const facts = [
    ["Run ID", run.id],
    ...(scope ? [["Scope", scope === "root" ? "Library" : scope === "object" ? "File" : scope]] : []),
    ["Queued", timestamp(run.created_at)],
    ...(run.started_at ? [["Started", timestamp(run.started_at)]] : []),
    ...(duration != null ? [["Elapsed", `${Math.floor(duration / 60)}m ${duration % 60}s`]] : []),
  ];
  return <Box component="section" aria-label="Processors and models" sx={{ fontFamily: "monospace", fontSize: 12, py: 0.75,
    "& span": { color: "text.secondary" }, "& > div": { display: "flex", flexWrap: "wrap", columnGap: 2 } }}>
    <Box>{facts.map(([key, value]) => <div key={key}><span>{key}</span> {value}</div>)}</Box>
    {(processors.length > 0 || models.length > 0) && <Box>
      {processors.length > 0 && <div><span>Processors</span> {processors.join(", ")}</div>}
      {models.map(([kind, model]) => <div key={kind}><span>{kind} model</span> {model.model || model.alias}
        {model.endpoint && ` · ${model.endpoint}`}</div>)}
    </Box>}
    {batch && <Box aria-label="Batch progress">
      <div><span>Files</span> {batch.completed_documents.toLocaleString()}/{batch.documents.toLocaleString()}</div>
      <div><span>Batches</span> {batch.completed_batches.toLocaleString()}/{batch.map_batches.toLocaleString()}</div>
      <div><span>Without text</span> {batch.documents_without_text.toLocaleString()}</div>
      <div><span>Characters</span> {batch.processed_characters.toLocaleString()}/{batch.text_characters.toLocaleString()}</div>
    </Box>}
    {!batch && run.workflow !== "scan" && (run.workflow !== "tool" || run.indexing_status) && <Box aria-label="Stage progress">
      {run.workflow !== "tool" && <div><span>Files processed</span> {(run.completed ?? 0).toLocaleString()}/{(run.total ?? 0).toLocaleString()}</div>}
      {Object.entries(counts).map(([key, value]) => key === "embedding" && run.indexing_status ? null :
        <div key={key}><span>{stageTitles[key as keyof typeof stageTitles]}</span> {value?.toLocaleString()}/{run.total?.toLocaleString()}</div>)}
      {run.indexing_status && <div><span>Embeddings</span> {processingStatus(run.indexing_status)}
        {data.index_total != null && ` · ${(data.index_completed ?? 0).toLocaleString()}/${data.index_total.toLocaleString()} documents`}</div>}
    </Box>}
  </Box>;
}

function RunLinks({ data }: { data: RunInspection }) {
  const { run, study } = data;
  const reader = wikiRunRoute(run);
  const source = run.scope ? questionSource(scopeKey(run.scope)) : {};
  return <>
    {"processing_plan_id" in run && typeof run.processing_plan_id === "string" && <ProcessingOptions planId={run.processing_plan_id} />}
    {run.workflow === "intake" && run.status === "done" && <>
      <Button component={Link} to="/browse?scan=processed">Browse saved files</Button>
      {data.has_documents ? <AskSources runId={run.id} label="Ask documents" />
        : run.collection_id && <AskSources scope={{ scope_type: "collection", collection_id: run.collection_id }} label="Ask documents" />}
    </>}
    {run.workflow === "scan" && <>
      <Button component={Link} to={"/library-overview?scan=" + run.id}>Analyze scan</Button>
      <AskSources scan={run.id} label="Ask about this scan" />
    </>}
    {study && <Button component={Link} to={analysisLink(run.id, source)}>{run.status === "done" ? "View analysis" : "View progress"}</Button>}
    {reader && <Button component={Link} to={reader}>Read wiki</Button>}
  </>;
}

function RunControls({ data, refresh }: { data: RunInspection; refresh: () => void }) {
  const { run } = data;
  const client = useQueryClient();
  const control = useMutation({
    mutationFn: (action: QueueControl) => controlProcessingRun(run.id, action),
    onSuccess: async () => {
      refresh();
      await client.invalidateQueries({ queryKey: ["processing-runs"] });
    },
  });
  const labels: Record<QueueControl, string> = {
    pause: "Pause", resume: "Resume", cancel: "Cancel",
    retry: run.scan ? "Retry unfinished folders" : data.issue_count && run.workflow !== "tool" ? "Retry failed files" : "Retry run",
    "retry-reading": "Retry reading", "retry-synthesis": "Retry summaries", "retry-enrichment": enricherLabels(run).retry,
    "retry-embeddings": run.indexing_status === "error" ? "Retry embeddings" : "Build embeddings from saved text",
  };
  return <Stack direction="row" alignItems="center" flexWrap="wrap" gap={0.5}>
    {data.controls.map(action => <Button key={action} color={action === "cancel" ? "error" : "primary"}
      disabled={control.isPending} onClick={() => control.mutate(action)}>{labels[action]}</Button>)}
    {data.can_requeue && !isActiveRun(run.status) && <ReviewRunFiles runId={run.id} bounded={data.sortable} />}
    {control.error && <Alert severity="error">{control.error.message}</Alert>}
    <RunLinks data={data} />
  </Stack>;
}

function Inspect({ id }: { id: string }) {
  const client = useQueryClient();
  const [filters, setFilters] = useState<InspectionFilter>(initialFilter);
  const [query, setQuery] = useState("");
  const filter = (patch: Partial<InspectionFilter>) => setFilters(current => ({ ...current, ...patch }));
  useEffect(() => {
    const timer = setTimeout(() => setQuery(filters.query), 250);
    return () => clearTimeout(timer);
  }, [filters.query]);
  const params = { ...filters, query };
  const inspection = useQuery({
    queryKey: ["processing-runs", "inspection", id, params],
    queryFn: ({ signal }) => inspectRun(id, params, signal),
    placeholderData: keepPreviousData, gcTime: 0,
    refetchInterval: result => isActiveRun(result.state.data?.run.status) ? 3000 : false,
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 2,
  });
  const data = inspection.data;
  const active = isActiveRun(data?.run.status);
  const workflow = data?.run.workflow;
  useEffect(() => {
    if (workflow === "intake" || workflow === "scan") {
      void client.invalidateQueries({ queryKey: ["workbench-home"] });
      if (!active) {
        void client.invalidateQueries({ queryKey: ["document-qa", "preview"] });
        void client.invalidateQueries({ queryKey: ["collection-scopes"] });
      }
    }
  }, [active, client, workflow]);
  if (inspection.error) return <Alert severity="error" action={<Button onClick={() => void inspection.refetch()}>Retry</Button>}>
    {inspection.error.message}</Alert>;
  if (!data) return <LinearProgress aria-label="Loading run" />;
  const { run, has_issues: issues } = data;
  const status = run.status === "done" && issues ? "Completed with issues" : runStatusLabel(run);
  const total = run.batch_progress?.documents ?? run.total;
  const completed = run.batch_progress?.completed_documents ?? run.completed ?? 0;
  return <>
    <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1} sx={{
      borderBottom: 1, borderColor: "divider", py: 0.5, "& .MuiButton-root": { fontSize: 12 },
    }}>
      <Stack direction="row" alignItems="center" gap={0.75} flexWrap="wrap" sx={{ mr: "auto" }}>
        <TerminalOutlined fontSize="small" color="action" />
        <Typography component="h1" variant="subtitle1" fontWeight={650}>{data.title}</Typography>
        <Typography variant="body2" fontWeight={600}
          color={run.status === "error" ? "error.main" : issues ? "warning.dark" : run.status === "done" ? "success.main" : "text.secondary"}>
          {status}
        </Typography>
      </Stack>
      <ReportActions key={run.started_at} id={id} />
    </Stack>
    {active && <LinearProgress aria-label="Run progress" sx={{ height: 2 }}
      variant={total && !run.scan ? "determinate" : "indeterminate"} value={Math.min(100, 100 * completed / (total || 1))} />}
    {issues && <RunIssues data={data} offset={filters.issue_offset} go={issue_offset => filter({ issue_offset })} />}
    <RunFacts data={data} />
    <RunControls data={data} refresh={() => { setFilters(initialFilter); setQuery(""); }} />
    <RunLog id={id} count={data.log_count} />
    {workflow === "scan" ? <ScanInventory run={run} /> :
      <RunFiles data={data} filters={filters} filter={filter} pending={inspection.isPlaceholderData} />}
  </>;
}

export function RunDetailsPage() {
  const { runId = "" } = useParams();
  const search = useLocation().state?.queueSearch;
  const queue = QUEUE_ACTIVITY_PATH + (typeof search === "string" && search.startsWith("?") ? search : "");
  return <Box sx={{ minWidth: 0, fontSize: 13, overflowWrap: "anywhere",
    "& .MuiButton-text": { minWidth: 0, py: 0.25, fontSize: 12, textTransform: "none" },
    "& .MuiButton-textPrimary:not(.Mui-disabled), & .MuiBreadcrumbs-root a": { color: "secondary.main" },
  }}>
    <Stack direction="row" alignItems="center" justifyContent="space-between" flexWrap="wrap" gap={1}>
      <PageBreadcrumbs parents={[{ label: "Queue", to: QUEUE_ACTIVITY_PATH }]} current={`Run diagnostics · ${runId.slice(0, 8)}`} />
      <Button component={Link} to={queue}>Back to queue</Button>
    </Stack>
    <Inspect key={runId} id={runId} />
  </Box>;
}
