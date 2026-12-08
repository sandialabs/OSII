import { useEffect, useState } from "react";
import {
  Alert, Button, Chip, IconButton, LinearProgress, Menu, MenuItem, Stack, TextField, Tooltip, Typography,
} from "@mui/material";
import HelpOutline from "@mui/icons-material/HelpOutline";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  controlProcessingRun, listQueueRows, recoverProcessingQueue, type QueueControl, type QueueFilters, type QueueRow,
} from "../../../api/queue";
import { isActiveRun } from "../../../domain/workflow";
import { buildFileRoute, buildRunRoute } from "../../../utils/routes";
import { QueueGrid } from "../components/QueueGrid";
import { QueueActionDialog, type QueueTarget } from "../components/QueueActionDialog";
import { RequeueFilesDialog } from "../components/RequeueFilesDialog";

const initialFilters: QueueFilters = {
  query: "", kind: "all", disposition: "all", sort: "priority", descending: false, offset: 0, limit: 50,
};
const controls: Record<QueueControl, string> = {
  pause: "Pause run", resume: "Resume run", cancel: "Cancel run", retry: "Retry run",
  "retry-reading": "Retry reading in run", "retry-synthesis": "Retry synthesis in run",
  "retry-enrichment": "Retry enrichment in run", "retry-embeddings": "Retry embeddings in run",
};

function availableFile(row: QueueRow) {
  return row.path && !isActiveRun(row.run_status) && !["paused", "staged"].includes(row.run_status);
}

export function QueueActivityPage() {
  const client = useQueryClient();
  const [filters, setFilters] = useState(initialFilters);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<Map<string, string>>(new Map());
  const [action, setAction] = useState<QueueTarget | null>();
  const [requeue, setRequeue] = useState(false);
  const [menu, setMenu] = useState<{ row: QueueRow; anchor: HTMLElement } | null>(null);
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
      setNotice({ text: control.startsWith("retry") ? "Retry queued." : "Run updated.", runId });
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

  return <Stack spacing={1.25}>
    <Stack direction="row" alignItems="center" justifyContent="space-between" gap={1} flexWrap="wrap">
      <Stack direction="row" alignItems="center" gap={1}>
        <Typography variant="h5" component="h1" fontWeight={750}>Queue</Typography>
        <Tooltip describeChild title="Each row is a file or scope in a recorded run. Stage colors show that run’s outcome. Open the run for diagnostics. A retry resumes the saved run. Requeue starts a new one.">
          <IconButton size="small" aria-label="Queue help"><HelpOutline fontSize="small" /></IconButton>
        </Tooltip>
        {data && <Typography variant="body2" color="text.secondary">{data.active_runs} active runs</Typography>}
      </Stack>
      <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
        {worker === false && <>
          <Chip size="small" color="error" label="Worker unavailable" />
          <Button size="small" onClick={() => recovery.mutate()} disabled={recovery.isPending}>Recover interrupted runs</Button>
        </>}
        <Button variant="contained" size="small" onClick={() => setAction(null)}>Queue action</Button>
      </Stack>
    </Stack>
    <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
      <TextField size="small" label="Find file, scope, or processor" value={search} onChange={event => setSearch(event.target.value)}
        slotProps={{ htmlInput: { maxLength: 240 } }} sx={{ minWidth: { xs: 220, sm: 265 } }} />
      <TextField size="small" select label="Disposition" value={filters.disposition} sx={{ minWidth: 140 }}
        onChange={event => setFilters(current => ({ ...current, disposition: event.target.value as QueueFilters["disposition"], offset: 0 }))}>
        <MenuItem value="all">All dispositions</MenuItem><MenuItem value="active">Active</MenuItem>
        <MenuItem value="failed">Needs attention</MenuItem><MenuItem value="completed">Completed</MenuItem><MenuItem value="cancelled">Cancelled</MenuItem>
      </TextField>
      <TextField size="small" select label="Scope" value={filters.kind} sx={{ minWidth: 120 }}
        onChange={event => setFilters(current => ({ ...current, kind: event.target.value as QueueFilters["kind"], offset: 0 }))}>
        <MenuItem value="all">All scopes</MenuItem><MenuItem value="object">Files</MenuItem>
        <MenuItem value="folder">Folders</MenuItem><MenuItem value="collection">Collections</MenuItem><MenuItem value="root">Library</MenuItem>
      </TextField>
      {selected.size > 0 && <>
        <Button size="small" variant="outlined" onClick={() => setRequeue(true)}>Requeue {selected.size} {selected.size === 1 ? "file" : "files"}</Button>
        <Button size="small" onClick={() => setSelected(new Map())}>Clear selection</Button>
      </>}
    </Stack>
    {error && <Alert severity="error" onClose={() => { operate.reset(); recovery.reset(); if (overview.isError) void overview.refetch(); }}>{error.message}</Alert>}
    {notice && <Alert severity="success" onClose={() => setNotice(undefined)}
      action={notice.runId && <Button size="small" component={Link} to={buildRunRoute(notice.runId)}>Open run</Button>}>{notice.text}</Alert>}
    <Stack sx={{ minWidth: 0 }}>
      {overview.isFetching && !overview.isPlaceholderData && overview.isPending && <LinearProgress aria-label="Loading queue" />}
      <QueueGrid rows={data?.rows ?? []} total={data?.total ?? 0} filters={filters} fetching={overview.isPlaceholderData}
        selected={selected} canSelect={row => Boolean(availableFile(row))}
        onSelect={updateSelection} onMenu={(row, anchor) => setMenu({ row, anchor })}
        onChange={change => setFilters(current => ({ ...current, ...change }))} />
    </Stack>
    <Menu anchorEl={menu?.anchor} open={Boolean(menu)} onClose={() => setMenu(null)}>
      {menu && <MenuItem component={Link} to={buildRunRoute(menu.row.run_id)} onClick={() => setMenu(null)}>Open run</MenuItem>}
      {menu?.row.scope?.scope_type === "object" && <MenuItem component={Link} to={buildFileRoute({ fileId: menu.row.scope.file_id })}
        onClick={() => setMenu(null)}>Open file</MenuItem>}
      {menu?.row.controls.map(control => <MenuItem key={control} disabled={operate.isPending}
        onClick={() => { operate.mutate({ runId: menu.row.run_id, control }); setMenu(null); }}>{controls[control]}</MenuItem>)}
      {menu && (menu.row.scope || availableFile(menu.row)) && !isActiveRun(menu.row.run_status) &&
        !["paused", "staged"].includes(menu.row.run_status) && <MenuItem onClick={() => {
        setAction({ scope: menu.row.scope, path: menu.row.path, name: menu.row.target });
        setMenu(null);
      }}>Queue another action</MenuItem>}
    </Menu>
    {action !== undefined && <QueueActionDialog target={action} onClose={() => setAction(undefined)} onQueued={queued} />}
    {requeue && <RequeueFilesDialog files={selected} onClose={() => setRequeue(false)} onQueued={queued} />}
  </Stack>;
}
