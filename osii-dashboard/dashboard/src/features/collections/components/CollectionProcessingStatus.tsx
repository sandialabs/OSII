import { useState } from "react";
import { Alert, Button, LinearProgress, MenuItem, Paper, Stack, TextField, Typography } from "@mui/material";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { apiJson } from "../../../api/client";
import { listProcessingRuns } from "../../../api/queue";
import { getScopeOverview } from "../../../api/scopes";
import { runStatusLabel, runTitle } from "../../../domain/processingRun";
import { queuePollInterval } from "../../../domain/workflow";
import { buildRunRoute, QUEUE_ACTIVITY_PATH } from "../../../utils/routes";
import { ProcessingFlowSelect } from "../../queue/components/ProcessingFlowSelect";

export function CollectionProcessingStatus({ collectionId }: { collectionId: string }) {
  const client = useQueryClient();
  const [flow, setFlow] = useState("bundled");
  const [mode, setMode] = useState("missing");
  const runs = useQuery({
    queryKey: ["processing-runs"], queryFn: listProcessingRuns,
    refetchInterval: query => queuePollInterval(query.state.data?.runs),
  });
  const recent = (runs.data?.runs ?? []).filter(run => run.collection_id === collectionId ||
    (run.scope?.scope_type === "collection" && run.scope.collection_id === collectionId));
  const scope = { scope_type: "collection", collection_id: collectionId } as const;
  const overview = useQuery({
    queryKey: ["scopes", "overview", scope, recent.map(run => [run.id, run.status, run.completed])],
    queryFn: () => getScopeOverview(scope),
  });
  const processing = overview.data?.processing;
  const total = overview.data?.file_count ?? 0;
  const queue = useMutation({
    mutationFn: () => apiJson<{ id: string }>(`/api/collections/${encodeURIComponent(collectionId)}/process`, {
      method: "POST", json: { processing_flow_id: flow, mode },
    }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["processing-runs"] }),
  });

  return <Stack spacing={1.5}>
    <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1.5}>
      {processing && Object.entries({
        "Text saved": processing.text_count, Summaries: processing.synthesis_count,
        Enrichments: processing.enrichment_count, "Indexed for search": processing.indexed_count,
      }).map(([label, count]) => <Typography key={label} variant="body2">
        {label} <strong>{count.toLocaleString()} / {total.toLocaleString()}</strong>
      </Typography>)}
      <Button size="small" color="secondary" component={Link} to={QUEUE_ACTIVITY_PATH} sx={{ ml: "auto" }}>View queue</Button>
    </Stack>
    {overview.isPending && <LinearProgress aria-label="Loading processing status" />}
    {overview.isError && <Alert severity="error">{overview.error.message}</Alert>}
    {overview.isSuccess && !total && <Typography>Add files to the collection before processing it.</Typography>}
    {total > 10000 && <Alert severity="info">Process up to 10,000 files at once in a smaller collection.</Alert>}
    {total > 0 && total <= 10000 && <Paper variant="outlined" sx={{ p: 1.5 }}>
      <Stack direction={{ xs: "column", md: "row" }} gap={1.5} alignItems={{ md: "flex-start" }}>
        <Stack sx={{ flex: 1 }}><ProcessingFlowSelect value={flow} onChange={setFlow} /></Stack>
        <TextField select size="small" label="Existing text" value={mode} onChange={event => setMode(event.target.value)}>
          <MenuItem value="missing">Keep saved text</MenuItem>
          <MenuItem value="reprocess">Read originals again and keep history</MenuItem>
        </TextField>
        <Button variant="contained" disabled={queue.isPending || overview.data?.permissions?.run === false}
          onClick={() => queue.mutate()}>{queue.isPending ? "Queueing…" : "Process collection"}</Button>
      </Stack>
    </Paper>}
    {queue.isError && <Alert severity="error">{queue.error.message}</Alert>}
    {queue.data && <Alert severity="success">Collection queued. <Link to={buildRunRoute(queue.data.id)}>View run</Link></Alert>}
    {runs.isError && <Alert severity="error">Could not load recent runs. {runs.error.message}</Alert>}
    {recent.length > 0 && <Stack alignItems="flex-start">
      <Typography component="h2" variant="subtitle2">Recent runs</Typography>
      {recent.slice(0, 5).map(run => <Button key={run.id} size="small" component={Link} to={buildRunRoute(run.id)}>
        {runTitle(run)} · {runStatusLabel(run)} · {new Date(run.created_at).toLocaleString()}
        {run.total ? ` · ${run.completed ?? 0}/${run.total} files` : ""}
      </Button>)}
    </Stack>}
  </Stack>;
}
