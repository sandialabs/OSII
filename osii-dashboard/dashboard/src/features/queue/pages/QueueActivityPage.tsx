import { useEffect, useRef, useState } from "react";
import {
  Alert, Button, Chip, IconButton, LinearProgress, MenuItem, Snackbar, Stack, TextField, Tooltip, Typography,
} from "@mui/material";
import HelpOutline from "@mui/icons-material/HelpOutline";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  controlProcessingRun, listQueueRows, recoverProcessingQueue, type QueueControl, type QueueFilters, type QueueRow, type QueueStage,
} from "../../../api/queue";
import { isActiveRun } from "../../../domain/workflow";
import { buildRunRoute } from "../../../utils/routes";
import { QueueGrid } from "../components/QueueGrid";
import { QueueActionDialog } from "../components/QueueActionDialog";
import type { QueueTarget } from "../components/QueueActionMap";
import { QueueRowActions } from "../components/QueueRowActions";
import { RequeueFilesDialog } from "../components/RequeueFilesDialog";

const initialFilters: QueueFilters = {
  query: "", kind: "all", disposition: "all", sort: "priority", descending: false, offset: 0, limit: 50,
};
const compactField = {
  "& .MuiInputBase-root": { height: 30, fontSize: "0.82rem" },
  "& .MuiInputLabel-root": { fontSize: "0.82rem" },
  "& .MuiInputLabel-root:not(.MuiInputLabel-shrink)": { top: -3 },
};

function availableFile(row: QueueRow) {
  return row.path && !isActiveRun(row.run_status) && !["paused", "staged"].includes(row.run_status);
}

export function QueueActivityPage() {
  const client = useQueryClient();
  const [filters, setFilters] = useState(initialFilters);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<Map<string, string>>(new Map());
  const [action, setAction] = useState<{ target: QueueTarget | null; stage?: QueueStage }>();
  const [requeue, setRequeue] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  const actionAnchor = useRef<HTMLElement | null>(null);
  const [notice, setNotice] = useState<{ text: string; runId?: string }>();
  useEffect(() => {
    const handle = setTimeout(() => setFilters(current =>
      current.query === search ? current : { ...current, query: search, offset: 0 }), 250);
    return () => clearTimeout(handle);
  }, [search]);

  const overview = useQuery({
    queryKey: ["processing-runs", "queue", filters],
    queryFn: ({ signal }) => listQueueRows(filters, signal),
    placeholderData: keepPreviousData,
    refetchInterval: query => query.state.data?.busy_runs ? 3000 : 30_000,
  });
  const refresh = () => client.invalidateQueries({ queryKey: ["processing-runs"] });
  const operate = useMutation({
    mutationFn: ({ runId, control }: { runId: string; control: QueueControl }) => controlProcessingRun(runId, control),
    onSuccess: (_, { runId, control }) => {
      setNotice({ text: control === "resume" ? "Run resumed." : control.startsWith("retry") ? "Retry queued." : "Run updated.", runId });
      void refresh();
    },
  });
  const recovery = useMutation({
    mutationFn: recoverProcessingQueue,
    onSuccess: result => {
      setNotice({ text: result.recovered_count ? `${result.recovered_count} interrupted runs recovered.` : "No interrupted runs to recover." });
      void refresh();
    },
  });
  const queued = (runId: string) => {
    setAction(undefined);
    if (requeue) setSelected(new Map());
    setRequeue(false);
    setNotice({ text: "Processing queued.", runId });
    void refresh();
  };
  const updateSelection = (rows: QueueRow[], checked: boolean) => {
    setSelected(current => {
      const next = new Map(current);
      for (const row of rows) {
        if (!row.path || !availableFile(row)) continue;
        if (checked) next.set(row.path, row.target);
        else next.delete(row.path);
      }
      return next;
    });
  };
  const data = overview.data;
  const error = overview.error || operate.error || recovery.error;
  const worker = data?.worker.available;
  const activeRow = overview.isPlaceholderData ? undefined : data?.rows.find(row => row.id === activeId);
  const closeActions = () => {
    setActiveId(null);
    actionAnchor.current?.focus();
  };

  return <Stack spacing={0.5} sx={{ flex: 1, minHeight: 175, minWidth: 0, "& .MuiButton-root": { textTransform: "none" } }}>
    <Stack direction="row" alignItems="center" columnGap={1} rowGap={0.625} flexWrap="wrap" sx={{ flexShrink: 0 }}>
      <Stack direction="row" alignItems="center" gap={0.375}>
        <Typography variant="h6" component="h1" fontWeight={750}>Queue</Typography>
        <Tooltip describeChild disableInteractive title="Open Actions on a row to see what you can run. Use Disposition to find paused or failed work. Choose Requeue to start a new run for selected files.">
          <IconButton size="small" aria-label="Queue help" sx={{ p: 0.375 }}><HelpOutline sx={{ fontSize: 17 }} /></IconButton>
        </Tooltip>
        {data && <Typography variant="caption" color="text.secondary" whiteSpace="nowrap">{data.active_runs} active</Typography>}
      </Stack>
      <TextField size="small" label="Find in queue" value={search} onChange={event => setSearch(event.target.value)}
        slotProps={{ htmlInput: { maxLength: 240 } }} sx={{ ...compactField, minWidth: 130, flex: "1 1 145px", maxWidth: 290 }} />
      <TextField size="small" select label="Disposition" value={filters.disposition} sx={{ ...compactField, minWidth: 134 }}
        onChange={event => setFilters(current => ({ ...current, disposition: event.target.value as QueueFilters["disposition"], offset: 0 }))}>
        <MenuItem value="all">All dispositions</MenuItem><MenuItem value="active">Active</MenuItem>
        <MenuItem value="paused">Paused</MenuItem>
        <MenuItem value="failed">Needs attention</MenuItem><MenuItem value="completed">Completed</MenuItem><MenuItem value="cancelled">Cancelled</MenuItem>
      </TextField>
      <TextField size="small" select label="Scope" value={filters.kind} sx={{ ...compactField, minWidth: 105 }}
        onChange={event => setFilters(current => ({ ...current, kind: event.target.value as QueueFilters["kind"], offset: 0 }))}>
        <MenuItem value="all">All scopes</MenuItem><MenuItem value="object">Files</MenuItem>
        <MenuItem value="folder">Folders</MenuItem><MenuItem value="collection">Collections</MenuItem><MenuItem value="root">Library</MenuItem>
      </TextField>
      {selected.size > 0 && <>
        <Button size="small" variant="outlined" color="secondary" sx={{ py: 0 }} onClick={() => setRequeue(true)}>Requeue {selected.size} {selected.size === 1 ? "file" : "files"}</Button>
        <Button size="small" color="secondary" sx={{ py: 0 }} onClick={() => setSelected(new Map())}>Clear selection</Button>
      </>}
      {worker === false && <>
        <Chip size="small" color="error" label="Worker unavailable" sx={{ height: 22 }} />
        <Button size="small" color="secondary" onClick={() => recovery.mutate()} disabled={recovery.isPending}>Recover runs</Button>
      </>}
      <Button variant="contained" color="secondary" size="small" sx={{ ml: "auto", py: 0.25 }}
        onClick={() => setAction({ target: null })}>Queue action</Button>
    </Stack>
    {error && <Alert severity="error" sx={{ py: 0 }} onClose={() => { operate.reset(); recovery.reset(); if (overview.isError) void overview.refetch(); }}>{error.message}</Alert>}
    {activeRow && <QueueRowActions row={activeRow} disabled={operate.isPending} onChoose={(target, stage) => setAction({ target, stage })}
      onControl={control => operate.mutate({ runId: activeRow.run_id, control })} onClose={closeActions} />}
    {overview.isFetching && !overview.isPlaceholderData && overview.isPending && <LinearProgress aria-label="Loading queue" />}
    <QueueGrid rows={data?.rows ?? []} total={data?.total ?? 0} filters={filters} fetching={overview.isPlaceholderData}
      selected={selected} activeId={activeRow?.id ?? null} canSelect={row => Boolean(availableFile(row))}
      onSelect={updateSelection}
      onActions={(row, anchor) => { actionAnchor.current = anchor; setActiveId(current => current === row.id ? null : row.id); }}
      resuming={operate.isPending} onResume={row => operate.mutate({ runId: row.run_id, control: "resume" })}
      onChange={change => setFilters(current => ({ ...current, ...change }))} />
    {notice && <Snackbar key={notice.runId ?? notice.text} open autoHideDuration={6000} onClose={() => setNotice(undefined)}>
      <Alert severity="success" onClose={() => setNotice(undefined)} sx={{ py: 0 }}
        action={notice.runId && <Button size="small" component={Link} to={buildRunRoute(notice.runId)}>Open run</Button>}>{notice.text}</Alert>
    </Snackbar>}
    {action && <QueueActionDialog target={action.target} initialStage={action.stage} onClose={() => setAction(undefined)} onQueued={queued} />}
    {requeue && <RequeueFilesDialog files={selected} onClose={() => setRequeue(false)} onQueued={queued} />}
  </Stack>;
}
