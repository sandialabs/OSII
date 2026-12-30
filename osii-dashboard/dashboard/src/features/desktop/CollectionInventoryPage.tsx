import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import {
  Alert, Button, Checkbox, LinearProgress, Paper, Stack, Table, TableBody, TableCell,
  TableContainer, TableHead, TableRow, TextField, Typography,
} from "@mui/material";
import { apiJson } from "../../api/client";
import type { PickedFile } from "../../components/discovery/LocationBrowser";
import { saveIntakeFiles, saveIntakeFolder } from "../queue/intakeSelection";
import { desktop } from "./workspaces";

const discovery = "/api/desktop-inventory";
const inventoryKey = ["desktop-inventory"];
type Scan = {id: number; status: string; observed_entries: number; failed: number; metadata_errors: number; manageable: boolean};
type Entry = {id: number; path: string; suffix: string; size_bytes: number | null; mtime_ns: number | null};
type Summary = {files: number; bytes: number; unknown_sizes: number; formats: {suffix: string; files: number}[]};
const active = (status?: string) => status === "queued" || status === "running";
const integer = new Intl.NumberFormat();
const date = new Intl.DateTimeFormat();
function size(value: number | null) {
  if (value === null) return "Unavailable";
  if (value < 1024) return integer.format(value) + " B";
  const unit = Math.min(Math.floor(Math.log(value) / Math.log(1024)), 3);
  return (value / 1024 ** unit).toFixed(1) + " " + ["B", "KiB", "MiB", "GiB"][unit];
}

export function CollectionInventoryPage() {
  if (!desktop?.workspaceInfo) return <Alert severity="info">Collection Inventory is available in OSII Standalone.</Alert>;
  return <Inventory />;
}

function Inventory() {
  const client = useQueryClient();
  const navigate = useNavigate();
  const [filters, setFilters] = useState({ name: "", suffix: "", path: "", minSize: "", since: "" });
  const [cursors, setCursors] = useState([0]);
  const [selected, setSelected] = useState<number[]>([]);
  const status = useQuery({
    queryKey: [...inventoryKey, "status"],
    queryFn: () => apiJson<{source_id: number | null; accessible: boolean; run: Scan | null}>(discovery + "/status"),
    refetchInterval: query => active(query.state.data?.run?.status) ? 1500 : 6000,
  });
  const run = status.data?.run;
  const scanning = active(run?.status);
  const sourceId = status.data?.source_id;
  const params = new URLSearchParams();
  if (sourceId) params.set("source_id", String(sourceId));
  for (const key of ["name", "suffix", "path"] as const) if (filters[key].trim()) params.set(key, filters[key].trim());
  if (Number(filters.minSize) > 0) params.set("min_bytes", String(Math.round(Number(filters.minSize) * 1024 ** 2)));
  if (filters.since) params.set("modified_after", String(Date.parse(filters.since) / 1000));
  const snapshot = [run?.id, run?.status];
  const cursor = cursors[cursors.length - 1];
  const entries = useQuery({
    queryKey: [...inventoryKey, "files", params.toString(), cursor, ...snapshot],
    enabled: Boolean(sourceId),
    queryFn: ({signal}) => apiJson<{items: Entry[]; next_cursor: number | null}>(
      `/api/volume/entries?${params}&cursor=${cursor}&limit=50`, {signal}),
    refetchInterval: scanning ? 6000 : false,
  });
  const summary = useQuery({
    queryKey: [...inventoryKey, "summary", params.toString(), ...snapshot],
    enabled: Boolean(sourceId) && !scanning,
    queryFn: ({signal}) => apiJson<Summary>(`/api/volume/summary?${params}`, {signal}),
  });
  const folders = useQuery({
    queryKey: [...inventoryKey, "folders", sourceId, ...snapshot],
    enabled: Boolean(sourceId) && !scanning,
    queryFn: () => apiJson<{items: {parent: string; bytes: number}[]}>(discovery + "/largest-folders"),
  });
  const scan = useMutation({
    mutationFn: (action: string) => apiJson<Scan>(action === "scan" ? discovery + "/scan" : `${discovery}/runs/${run?.id}/${action}`,
      {method: "POST"}),
    onSuccess: () => { setSelected([]); setCursors([0]); void client.invalidateQueries({queryKey: inventoryKey}); },
  });
  const stage = useMutation({
    mutationFn: () => apiJson<{files: PickedFile[]}>(discovery + "/select", {method: "POST", json: {ids: selected}}),
    onSuccess: ({files}) => {
      saveIntakeFiles(files);
      saveIntakeFolder(null);
      navigate("/intake/advanced");
    },
  });
  const updateFilter = (key: keyof typeof filters, value: string) => {
    setFilters(current => ({...current, [key]: value}));
    setCursors([0]);
  };

  return <Stack component="section" spacing={1.5}>
    <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
      <Typography component="h1" variant="h5" fontWeight={750} sx={{mr: "auto"}}>Collection Inventory</Typography>
      <Button variant="outlined" color="secondary" disabled={!selected.length || !status.data?.accessible || stage.isPending}
        onClick={() => stage.mutate()}>Send {selected.length || ""} selected to Intake</Button>
      {run?.manageable && scanning
        ? <Button color="secondary" onClick={() => scan.mutate("pause")} disabled={scan.isPending}>Pause</Button>
        : run?.manageable && run.status === "paused"
          ? <Button variant="contained" onClick={() => scan.mutate("resume")} disabled={scan.isPending || !status.data?.accessible}>Resume</Button>
          : <Button variant="contained" onClick={() => scan.mutate("scan")} disabled={scan.isPending || scanning || !status.data?.accessible}>Scan file details</Button>}
      {run?.manageable && (scanning || run.status === "paused") &&
        <Button color="secondary" onClick={() => scan.mutate("cancel")} disabled={scan.isPending}>Cancel scan</Button>}
    </Stack>
    {status.data?.accessible === false && <Alert severity="warning">The document folder is unavailable. Showing saved inventory where available.</Alert>}
    {(status.error || entries.error || summary.error || folders.error || scan.error || stage.error) &&
      <Alert severity="error">{(status.error || entries.error || summary.error || folders.error || scan.error || stage.error)?.message}</Alert>}
    {scanning && <LinearProgress aria-label="Scanning file details" />}
    {run && <Typography variant="body2" role="status" color="text.secondary">
      {integer.format(run.observed_entries)} entries observed · {run.status}
      {run.failed || run.metadata_errors ? " · Some entries could not be read" : ""}
    </Typography>}
    {summary.data && <Typography variant="body2">
      {integer.format(summary.data.files)} files · {size(summary.data.bytes)}
      {summary.data.unknown_sizes > 0 && ` · ${integer.format(summary.data.unknown_sizes)} sizes unavailable`}
      {summary.data.formats.slice(0, 4).map(format => ` · ${format.suffix || "No extension"} ${integer.format(format.files)}`)}
    </Typography>}
    {!!folders.data?.items.length && <Typography variant="body2" color="text.secondary">
      Largest folders by direct file size {folders.data.items.map(folder => `${folder.parent || "Root"} (${size(folder.bytes)})`).join(" · ")}
    </Typography>}
    <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
      <TextField size="small" label="File name" value={filters.name} onChange={e => updateFilter("name", e.target.value)} />
      <TextField size="small" label="File extension" value={filters.suffix} onChange={e => updateFilter("suffix", e.target.value)} />
      <TextField size="small" label="Folder prefix" value={filters.path} onChange={e => updateFilter("path", e.target.value)} />
      <TextField size="small" label="Minimum MiB" type="number" value={filters.minSize} onChange={e => updateFilter("minSize", e.target.value)} />
      <TextField size="small" label="Modified since" type="date" slotProps={{inputLabel: {shrink: true}}}
        value={filters.since} onChange={e => updateFilter("since", e.target.value)} />
    </Stack>
    <TableContainer component={Paper} variant="outlined">
      <Table size="small" aria-label="File inventory">
        <TableHead><TableRow>{["Select", "Path", "Type", "Size", "Modified"].map(label => <TableCell key={label}>{label}</TableCell>)}</TableRow></TableHead>
        <TableBody>
          {(entries.data?.items ?? []).map(item => <TableRow key={item.id}>
            <TableCell><Checkbox size="small" checked={selected.includes(item.id)}
              disabled={item.size_bytes === null || (selected.length === 500 && !selected.includes(item.id))}
              slotProps={{input: {"aria-label": "Select " + item.path}}}
              onChange={(_, checked) => setSelected(current => checked ? [...current, item.id] : current.filter(id => id !== item.id))} /></TableCell>
            <TableCell sx={{overflowWrap: "anywhere"}}>{item.path}</TableCell><TableCell>{item.suffix || "—"}</TableCell>
            <TableCell>{size(item.size_bytes)}</TableCell><TableCell>{item.mtime_ns ? date.format(item.mtime_ns / 1_000_000) : "—"}</TableCell>
          </TableRow>)}
          {!entries.isFetching && !entries.data?.items.length &&
            <TableRow><TableCell colSpan={5}>{run ? "No matching files yet." : "Run a metadata scan to list the files in this folder."}</TableCell></TableRow>}
        </TableBody>
      </Table>
    </TableContainer>
    <Stack direction="row" spacing={1} alignItems="center">
      <Button size="small" disabled={cursors.length === 1} onClick={() => setCursors(cursors.slice(0, -1))}>Previous</Button>
      <Typography variant="caption">Page {cursors.length}</Typography>
      <Button size="small" disabled={!entries.data?.next_cursor} onClick={() => {
        const next = entries.data?.next_cursor;
        if (next) setCursors([...cursors, next]);
      }}>Next</Button>
      {!!selected.length && <Button size="small" onClick={() => setSelected([])}>Clear selection</Button>}
    </Stack>
  </Stack>;
}
