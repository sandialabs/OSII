import { useEffect, useState } from "react";
import { Alert, Box, Button, LinearProgress, Stack, Typography } from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ApiError } from "../../api/client";
import { getProcessingRun, getQueueActivity } from "../../api/queue";
import { buildRunRoute, QUEUE_ACTIVITY_PATH } from "../../utils/routes";
import type { AnalysisData } from "./api";
import { active, describeStep, duration, guidance, queueState, safeDetail, waiting } from "./status";

function useElapsed(since?: number) {
  const [start] = useState(Date.now);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return Math.max(0, (now - (since ?? start)) / 1000);
}

export function Pending({ label }: { label: string }) {
  const elapsed = useElapsed();
  return <Stack spacing={0.5}>
    <LinearProgress color="secondary" />
    <Typography variant="caption">{label} · {duration(elapsed)}</Typography>
  </Stack>;
}

export function Issue({ title, error, context, check, submission = false, warning = false }: {
  title: string; error: Error | string; context?: string; check?: () => void; submission?: boolean; warning?: boolean;
}) {
  const [copy, setCopy] = useState<"copied" | "manual">();
  const message = safeDetail(typeof error === "string" ? error : error.message);
  const http = error instanceof ApiError ? "HTTP " + error.status : "";
  const hint = guidance(http + " " + message);
  const details = ["Document Q&A", title, context, http, message].filter(Boolean).join("\n");
  return <Alert severity={warning ? "warning" : "error"} sx={{ overflowWrap: "anywhere", "& .MuiAlert-message": { minWidth: 0 } }}>
    <b>{title}</b>{http && !message.includes(http) && " · " + http}
    <Box sx={{ maxHeight: 144, overflow: "auto", whiteSpace: "pre-wrap" }}>{message}</Box>
    {hint && <div>{hint}</div>}
    {submission && <div>Check Queue before submitting again.</div>}
    <Stack direction="row" flexWrap="wrap" gap={1} mt={0.5}>
      {check && <Button color="inherit" size="small" onClick={check}>Check again</Button>}
      {submission && <Button color="inherit" size="small" component={Link} to={QUEUE_ACTIVITY_PATH}>Queue</Button>}
      {hint && <Button color="inherit" size="small" component={Link} to="/services">Services</Button>}
      <Button size="small" color="inherit" onClick={async () => {
        try { await navigator.clipboard.writeText(details); setCopy("copied"); }
        catch { setCopy("manual"); }
      }}>{copy === "copied" ? "Copied" : "Copy details"}</Button>
    </Stack>
    {copy === "manual" && <textarea aria-label="Diagnostic details" readOnly autoFocus onFocus={e => e.target.select()}
      style={{ width: "100%" }} rows={5} value={details} />}
  </Alert>;
}

function ProgressWatch() {
  const seconds = useElapsed();
  return seconds >= 120 ? <Typography variant="caption" color="warning.dark">
    No change in progress for {duration(seconds)}. A long request may still be running.
  </Typography> : null;
}

function Submitted({ id }: { id: string }) {
  const run = useQuery({
    queryKey: ["processing-runs", "detail", id],
    queryFn: ({ signal }) => getProcessingRun(id, signal),
    staleTime: 30_000, retry: false,
  });
  const since = Date.parse(run.data?.created_at ?? "");
  const elapsed = useElapsed(since);
  return Number.isFinite(since) ? <Typography variant="caption" color="text.secondary">
    Submitted {duration(elapsed)} ago
  </Typography> : null;
}

// Reuse the persistent Queue indicator's data and polling cadence.
function useActivity(enabled = true) {
  return useQuery({
    queryKey: ["processing-runs", "activity"],
    queryFn: ({ signal }) => getQueueActivity(signal),
    enabled, staleTime: 3500, retry: false,
  });
}

export function QueueNotice() {
  const activity = useActivity();
  const queue = activity.data;
  if (activity.isError || !queue || (queue.worker_available && !queue.running && !queue.queued)) return null;
  return <Typography variant="body2" color="text.secondary">
    <Link to={QUEUE_ACTIVITY_PATH}>Queue</Link> · {queue.worker_available
      ? [queue.running && queue.running + " running", queue.queued && queue.queued + " queued"].filter(Boolean).join(" · ") +
        ". Analysis may have to wait."
      : "Worker unavailable. Analysis will wait until it reconnects."}
  </Typography>;
}

export function RunStatus({ data, model, check }: { data: AnalysisData; model?: string; check: () => void }) {
  const { coverage, progress, status, run_id: id } = data;
  const activity = useActivity(active(status));
  const queue = activity.isError ? undefined : activity.data;
  const state = queueState(data, queue);
  const queued = waiting(status);
  const others = queued && queue?.worker_available && !queue.runs.some(r => r.run_id === id)
    ? queue.runs.filter(r => r.run_id !== id) : [];
  const step = describeStep(data);
  const offline = active(status) && queue?.worker_available === false;
  const running = status === "running" && !offline;
  const phase = progress ?? { completed: coverage.completed_batches, total: coverage.map_batches };
  const documents = coverage.completed_documents + " / " + coverage.documents + " documents";
  const context = ["Run " + id, model, step, documents].filter(Boolean).join("\n");
  if (status === "error" || data.error) return <Issue title={"Analysis failed · " + step}
    context={context} error={data.error || "Open the run to inspect the worker error."} check={check} />;
  return <Stack spacing={0.75}>
    {!data.result && !data.review?.answer && <Stack gap={0.75} direction="row" alignItems="baseline" flexWrap="wrap">
      <Typography role="status" fontWeight={700} variant="body2" color={offline ? "warning.dark" : undefined}>{state}</Typography>
      {queued && <Submitted id={id} />}
      {active(status) && <Button size="small" component={Link} to={QUEUE_ACTIVITY_PATH}>Queue</Button>}
      {status === "paused" && !data.review && <Button size="small" component={Link} to={buildRunRoute(id)}>Open run to resume</Button>}
    </Stack>}
    {offline && <Alert severity="warning">No recent worker heartbeat. Check that the OSII worker is running.</Alert>}
    {active(status) && activity.isError && <Issue title="Queue status unavailable" error={activity.error} warning
      context={context} check={() => void activity.refetch()} />}
    {others.map(run => <Typography key={run.run_id} variant="body2">
      Running now · <Link to={buildRunRoute(run.run_id)}>{run.title}</Link>
      {run.total != null && run.completed != null && " · " + run.completed + "/" + run.total + " complete"}
      {run.stage && " · " + run.stage}
    </Typography>)}
    {running && <>
      <Typography variant="body2">{step}</Typography>
      {phase.total > 1 ? <LinearProgress color="secondary" aria-label={progress ? "Review groups" : "Text batches"}
        variant="determinate" value={100 * phase.completed / phase.total} /> : <LinearProgress color="secondary" />}
      <ProgressWatch key={step} />
    </>}
    {!data.review && <Typography variant="body2" sx={{ fontVariantNumeric: "tabular-nums" }}>
      {queued && !coverage.completed_batches ? <b>{coverage.documents} documents selected</b> :
        <><b>{documents}</b> · {coverage.processed_characters.toLocaleString()} characters checked</>}
      {coverage.documents_without_text > 0 && " · " + coverage.documents_without_text + " missing text"}
      {!data.result && model && " · " + model}
    </Typography>}
  </Stack>;
}
