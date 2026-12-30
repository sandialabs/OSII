import { ProcessingOptions } from "../../../components/discovery/ProcessingOptions";
import { usePageWindow } from "../../../hooks/usePageWindow";
import { useEffect, useMemo, useState } from "react";
import {
  Alert, Box, Button, IconButton, InputAdornment, LinearProgress, MenuItem, Snackbar, Stack, TextField, Tooltip, Typography,
} from "@mui/material";
import Add from "@mui/icons-material/Add";
import History from "@mui/icons-material/History";
import Refresh from "@mui/icons-material/Refresh";
import Search from "@mui/icons-material/Search";
import FilterAltOff from "@mui/icons-material/FilterAltOff";
import Close from "@mui/icons-material/Close";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation } from "react-router-dom";
import {
  controlProcessingRun, listQueueRows, queueStages, recoverProcessingQueue, type QueueControl, type QueueFilters, type QueueRow,
} from "../../../api/queue";
import { isActiveRun } from "../../../domain/workflow";
import { buildRunRoute } from "../../../utils/routes";
import { RunBuilderButton } from "../components/RunBuilder";
import { ScanButton, ScanProgress } from "../components/ScanButton";
import { QueueGrid } from "../components/QueueGrid";
import { QueueActivityIndicator } from "../components/QueueActivityIndicator";
import { QueueActionDialog } from "../components/QueueActionDialog";
import type { QueueChoice, QueueTarget } from "../components/QueueActionMap";
import { QueueRowActions } from "../components/QueueRowActions";
import { RequeueFilesDialog } from "../components/RequeueFilesDialog";
import { QueueHelp, stageTitles } from "../components/QueueStatus";
import { dispositions, initialFilters, scopeOptions, useQueueFilters } from "../queueFilters";

const compactField = {
  "& .MuiInputBase-root": { height: 30, fontSize: "0.82rem" },
  "& .MuiInputLabel-root": { fontSize: "0.82rem" },
  "& .MuiInputLabel-root:not(.MuiInputLabel-shrink)": { top: -3 },
};

function availableFile(row: QueueRow) {
  return row.path && !isActiveRun(row.run_status) && !["paused", "staged"].includes(row.run_status);
}

export function QueueActivityPage() {
  const { search: queueSearch } = useLocation();
  const client = useQueryClient();
  const { filters, change } = useQueueFilters();
  const [search, setSearch] = useState(filters.query);
  const filtered = Boolean(filters.group || filters.query || filters.kind !== "all" || filters.stage !== "all" || filters.disposition !== "all");
  const reset = () => {
    setSearch("");
    change({ ...initialFilters, limit: filters.limit });
  };
  const [selection, setSelected] = useState<Map<string, QueueRow>>(new Map());
  const selected = useMemo(() => new Map(Array.from(selection, ([path, row]) => [path, row.target])), [selection]);
  const selectedIds = [...selection.values()].flatMap(row => row.scope?.scope_type === "object" ? [row.scope.file_id] : []);
  const [action, setAction] = useState<{ target: QueueTarget | null; choice?: QueueChoice }>();
  const [requeue, setRequeue] = useState(false);
  const [panel, setPanel] = useState<{ id: string; anchor: HTMLElement }>();
  const [notice, setNotice] = useState<{ text: string; runId?: string }>();
  useEffect(() => { setSearch(filters.query); }, [filters.query]);
  useEffect(() => {
    if (filters.query === search) return;
    const handle = setTimeout(() => change({ query: search }), 250);
    return () => clearTimeout(handle);
  }, [search, filters.query, change]);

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
        if (checked) next.set(row.path, row);
        else next.delete(row.path);
      }
      return next;
    });
  };
  const data = overview.data;
  const scan = data?.scan_job;
  const error = overview.error || operate.error || recovery.error;
  const worker = data?.worker.available;
  const window = usePageWindow({
    queryKey: ["processing-runs", "queue", filters], start: filters.offset,
    initial: { rows: data?.rows ?? [], next: data && filters.offset + filters.limit < data.total ? filters.offset + filters.limit : null },
    previous: offset => offset > 0 ? offset - filters.limit : null,
    disabled: !data || overview.isPlaceholderData, refresh: data?.busy_runs ? 3000 : 30_000,
    load: async (offset, signal) => {
      const page = await listQueueRows({ ...filters, offset }, signal);
      return { rows: page.rows, next: offset + filters.limit < page.total ? offset + filters.limit : null };
    },
  });
  const activeRow = overview.isPlaceholderData ? undefined : window.pages.flatMap(page => page.rows).find(row => row.id === panel?.id);
  useEffect(() => {
    if (panel && !activeRow) setPanel(undefined);
    if (data && !overview.isPlaceholderData && filters.offset && filters.offset >= data.total) {
      change({ offset: Math.floor(Math.max(data.total - 1, 0) / filters.limit) * filters.limit });
    }
  }, [panel, activeRow, data, overview.isPlaceholderData, filters, change]);
  return <Stack spacing={0.5} sx={{ flex: 1, minHeight: 175, minWidth: 0, "& .MuiButton-root": { textTransform: "none" } }}>
    <Stack direction="row" alignItems="center" columnGap={0.75} rowGap={0.5} flexWrap="wrap" sx={{ flexShrink: 0 }}>
      <Stack direction="row" alignItems="center" gap={0.25}>
        <Typography variant="h6" component="h1" fontWeight={750}>Queue</Typography>
        <QueueHelp canScan={Boolean(data?.scan_source)} />
        <QueueActivityIndicator />
      </Stack>
      {(["paused", "failed"] as const).map(key => {
        const count = data?.counts?.[key] ?? 0;
        const chosen = filters.disposition === key;
        const paused = key === "paused";
        if (!count && !chosen) return null;
        return <Tooltip key={key} describeChild title={paused ? "Show paused rows" : "Show failed, blocked and partial results in this view"}>
          <Button color={paused ? "warning" : "error"} size="small" variant={chosen ? "contained" : "outlined"}
            onClick={() => change({ disposition: chosen ? "all" : key })} aria-pressed={chosen}
            sx={{ py: 0, minWidth: 0, fontSize: "0.75rem" }}>
            {count?.toLocaleString()} {paused ? "paused" : count === 1 ? "issue" : "issues"}
          </Button>
        </Tooltip>;
      })}
      <Stack direction="row" gap={0.5} alignItems="center" flexWrap="wrap" sx={{ ml: "auto" }}>
        {(filtered || filters.sort !== "work" || filters.offset > 0 || search) && <Tooltip title="Reset filters and sort">
          <IconButton size="small" color="secondary" aria-label="Reset filters and sort" onClick={reset}><FilterAltOff fontSize="small" /></IconButton>
        </Tooltip>}
        <Tooltip describeChild title={filters.view === "current" ? "Show every attempt" : "Return to current work"}>
          <Button size="small" color="secondary" aria-pressed={filters.view === "history"}
            variant={filters.view === "history" ? "outlined" : "text"} sx={{ py: 0.25 }} startIcon={<History />}
            onClick={() => change({ view: filters.view === "current" ? "history" : "current", group: "" })}>
            {filters.group ? "Run history ×" : "History"}
          </Button>
        </Tooltip>
        <Tooltip title="Refresh queue">
          <IconButton size="small" aria-label="Refresh queue" onClick={() => void refresh()}><Refresh fontSize="small" /></IconButton>
        </Tooltip>
        <Button component={Link} to="/intake" size="small" color="secondary">Intake &amp; Setup</Button>
        <Button component={Link} to={"/services?scope=" + filters.kind} size="small" color="secondary">Services</Button>
        {data?.scan_source && <ScanButton source={data.scan_source} job={scan} />}
        {selection.size === 0 ? <ProcessingOptions /> : selectedIds.length === selection.size &&
          <ProcessingOptions fileIds={selectedIds} label={selectedIds.length.toLocaleString() + " selected files"} />}
        <RunBuilderButton source={{ paths: [...selected.keys()] }} />
        <Button variant="contained" color="secondary" size="small" startIcon={<Add />} sx={{ py: 0.25 }}
          onClick={() => setAction({ target: null })}>New run</Button>
      </Stack>
    </Stack>
    <Box sx={{ display: "grid", gap: 0.75, gridTemplateColumns: { xs: "1fr 1fr", sm: "minmax(145px, 1fr) 120px 134px 150px" }, pt: 0.5, pb: 0.25 }}>
      <TextField size="small" placeholder="Find in queue" title="Search names, paths, processors, statuses or run IDs" value={search} onChange={event => setSearch(event.target.value)}
        onKeyDown={event => { if (event.key === "Escape") setSearch(""); }}
        slotProps={{ htmlInput: { maxLength: 240, "aria-label": "Find in queue" }, input: {
          startAdornment: <InputAdornment position="start"><Search sx={{ fontSize: 18 }} /></InputAdornment>,
          endAdornment: search && <IconButton size="small" edge="end" aria-label="Clear search" onClick={() => setSearch("")}><Close sx={{ fontSize: 16 }} /></IconButton>,
        } }} sx={{ ...compactField, minWidth: 0 }} />
      <TextField size="small" select label="Scope" value={filters.kind} sx={compactField}
        onChange={event => change({ kind: event.target.value as QueueFilters["kind"] })}>
        {Object.entries(scopeOptions).map(([value, label]) => <MenuItem key={value} value={value}>{label}</MenuItem>)}
      </TextField>
      <TextField size="small" select label="Step" value={filters.stage} sx={compactField}
        onChange={event => change({ stage: event.target.value as QueueFilters["stage"] })}>
        <MenuItem value="all">All steps</MenuItem>
        {queueStages.filter(stage => stage !== "scan" || data?.scan_source).map(stage => <MenuItem key={stage} value={stage}>{stageTitles[stage]}</MenuItem>)}
      </TextField>
      <TextField size="small" select label={filters.stage === "all" ? "Disposition" : "Step status"} value={filters.disposition} sx={compactField}
        slotProps={{ select: { renderValue: () => dispositions[filters.disposition] } }}
        onChange={event => change({ disposition: event.target.value as QueueFilters["disposition"] })}>
        {Object.entries(dispositions).map(([value, label]) => <MenuItem key={value} value={value} aria-label={label}>
          {label}
          <Typography variant="caption" color="text.secondary" sx={{ ml: "auto", pl: 2 }}>
            {data?.counts?.[value as QueueFilters["disposition"]]?.toLocaleString()}
          </Typography>
        </MenuItem>)}
      </TextField>
    </Box>
    {scan && <ScanProgress job={scan} disabled={operate.isPending || overview.isPlaceholderData}
      onControl={control => operate.mutate({ runId: scan.run_id, control })} />}
    {worker === false && Boolean(data?.busy_runs) && <Alert severity="warning" sx={{ py: 0 }} action={
      <Button size="small" color="inherit" onClick={() => recovery.mutate()} disabled={recovery.isPending}>Recover runs</Button>
    }>Worker unavailable</Alert>}
    {error && <Alert severity="error" sx={{ py: 0 }} onClose={() => { operate.reset(); recovery.reset(); if (overview.isError) void overview.refetch(); }}>{error.message}</Alert>}
    {activeRow && panel && <QueueRowActions row={activeRow} anchor={panel.anchor} disabled={operate.isPending}
      onChoose={(target, choice) => { setPanel(undefined); setAction({ target, choice }); }}
      onControl={control => { setPanel(undefined); operate.mutate({ runId: activeRow.run_id, control }); }}
      onClose={() => setPanel(undefined)} />}
    {(overview.isPending || overview.isPlaceholderData) && <LinearProgress aria-label="Loading queue" />}
    {window.warning}
    <QueueGrid showScan={Boolean(data?.scan_source)} window={window} total={data?.total ?? 0} filters={filters} fetching={overview.isPlaceholderData}
      selected={selected} activeId={activeRow?.id ?? null} canSelect={row => Boolean(availableFile(row))}
      empty={overview.isPending ? "loading" : overview.isError ? "error" : filtered ? "filtered" : "new"}
      onSelect={updateSelection} onClear={() => setSelected(new Map())} onRequeue={() => setRequeue(true)}
      onActions={(row, anchor) => setPanel({ id: row.id, anchor })}
      resuming={operate.isPending} onResume={row => operate.mutate({ runId: row.run_id, control: "resume" })}
      onReset={reset} onChange={change} />
    {notice && <Snackbar key={notice.runId ?? notice.text} open autoHideDuration={6000} onClose={() => setNotice(undefined)}>
      <Alert severity="success" onClose={() => setNotice(undefined)} sx={{ py: 0 }}
        action={notice.runId && <Button size="small" component={Link} state={{ queueSearch }} to={buildRunRoute(notice.runId)}>Open run</Button>}>{notice.text}</Alert>
    </Snackbar>}
    {action && <QueueActionDialog target={action.target} initialChoice={action.choice} onClose={() => setAction(undefined)} onQueued={queued} />}
    {requeue && <RequeueFilesDialog files={selected} onClose={() => setRequeue(false)} onQueued={queued} />}
  </Stack>;
}
