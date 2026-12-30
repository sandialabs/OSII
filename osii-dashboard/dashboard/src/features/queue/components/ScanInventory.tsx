import { usePageWindow } from "../../../hooks/usePageWindow";
import { useEffect, useState } from "react";
import {
  Alert, Box, Button, Checkbox, Chip, LinearProgress, MenuItem, Paper, Stack, Table, TableBody, TableCell,
  TableContainer, TableHead, TableRow, TableSortLabel, TextField, Tooltip, Typography,
} from "@mui/material";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type InventoryOrder, type ScannedFile, scanInventory } from "../../../api/queue";
import type { ProcessingRun } from "../../../api/types";
import { isActiveRun } from "../../../domain/workflow";
import { useNavigate } from "react-router-dom";
import { RequeueFilesDialog } from "./RequeueFilesDialog";
import { buildRunRoute } from "../../../utils/routes";
import { formatFileSize } from "../../files/components/FileCard";

const date = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });
function DateCell({ value }: { value: number | null }) {
  return <TableCell sx={{ whiteSpace: "nowrap" }} title={value === null ? "Creation date unavailable" : new Date(value).toLocaleString()}>
    {value === null ? "—" : date.format(value)}
  </TableCell>;
}

export function ReviewScan({ id, entries, onClose }: { id: string; entries: ScannedFile[]; onClose: () => void }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const selected = new Map(entries.map(entry => [String(entry.id), entry]));
  const paths = new Map([...selected].map(([key, entry]) => [key, [entry.folder, entry.name].filter(Boolean).join("/")]));
  return <RequeueFilesDialog files={paths} scan={{ id, entries: selected }} onClose={onClose}
    onQueued={key => {
      void client.invalidateQueries({ queryKey: ["processing-runs"] });
      navigate(buildRunRoute(key));
    }} />;
}

export function ScanInventory({ run, analyze = false }: { run: Pick<ProcessingRun, "id" | "status">; analyze?: boolean }) {
  const [selected, setSelected] = useState(new Map<number, ScannedFile>());
  const [review, setReview] = useState(false);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [folder, setFolder] = useState<string>();
  useEffect(() => {
    if (search === query) return;
    const handle = setTimeout(() => { setQuery(search); setPages([0]); }, 250);
    return () => clearTimeout(handle);
  }, [search, query]);
  const client = useQueryClient();
  const [order, setOrder] = useState<InventoryOrder>("found");
  const [pages, setPages] = useState([0]);
  const [filter, setFilter] = useState("all");
  const after = pages[pages.length - 1];
  const active = isActiveRun(run.status);
  useEffect(() => {
    if (!active) {
      void client.invalidateQueries({ queryKey: ["processing-runs", "activity"] });
      void client.invalidateQueries({ queryKey: ["workbench-home"] });
    }
  }, [active, client]);
  const issues = filter === "issues";
  const suffix = filter.startsWith("type:") ? filter.slice(5) : null;
  const inventory = useQuery({
    // Fetch one final snapshot on completion, even if the last poll returned an empty page.
    queryKey: ["processing-runs", "inventory", run.id, run.status, after, filter, order, query, folder],
    queryFn: ({ signal }) => scanInventory(run.id, after, suffix, issues, order, signal, query, folder),
    refetchInterval: active ? 3000 : false,
  });
  const data = inventory.data?.inventory;
  const inventoryWindow = usePageWindow({
    queryKey: ["processing-runs", "inventory", run.id, run.status, filter, order, query, folder],
    start: after, initial: { rows: data?.entries ?? [], next: data?.next ?? null },
    refresh: active ? 3000 : false,
    load: async (cursor, signal) => {
      const result = await scanInventory(run.id, cursor, suffix, issues, order, signal, query, folder);
      return { rows: result.inventory?.entries ?? [], next: result.inventory?.next ?? null };
    },
  });
  const trail = [...pages.slice(0, -1), ...inventoryWindow.offsets.slice(0, inventoryWindow.position + 1)];
  const nextPage = inventoryWindow.current.next;
  const visible = inventoryWindow.current.rows.filter((entry): entry is ScannedFile => "name" in entry) ?? [];
  const checked = visible.filter(entry => selected.has(entry.id)).length;
  const select = (entries: ScannedFile[], value: boolean) => {
    const next = new Map(selected);
    for (const entry of entries) {
      if (value) next.set(entry.id, entry);
      else next.delete(entry.id);
    }
    if (next.size <= 500) setSelected(next);
  };
  const choose = (value: string) => { setFilter(value); setPages([0]); };
  const sort = (label: string, descending: InventoryOrder, ascending: InventoryOrder) => {
    const direction = order === ascending ? "asc" : order === descending ? "desc" : false;
    return <TableCell align={label === "Size" ? "right" : "left"} sortDirection={direction}>
      <TableSortLabel active={Boolean(direction)} direction={direction || "desc"} onClick={() => {
        setOrder(direction === "desc" ? ascending : descending);
        setPages([0]);
      }}>{label}</TableSortLabel>
    </TableCell>;
  };
  if (inventory.isError) return <Alert severity="error">{inventory.error.message}</Alert>;
  const selection = [...selected.values()];
  return <Stack component="section" aria-label="File inventory" spacing={1}>
    <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
      <TextField size="small" label="Find files or folders" value={search} onChange={e => setSearch(e.target.value)}
        inputProps={{ maxLength: 256 }} sx={{ flex: "1 1 210px" }} />
      {folder !== undefined && <Chip label={folder || "/"} onDelete={() => { setFolder(undefined); setPages([0]); }} />}
      {!!selection.length && <>
        <Button size="small" onClick={() => setSelected(new Map())}>Clear</Button>
        <Button size="small" variant="contained" color="secondary" onClick={() => setReview(true)}>
          Review &amp; queue {selection.length} · {formatFileSize(selection.reduce((sum, file) => sum + file.bytes, 0))}
        </Button>
      </>}
    </Stack>
    {review && <ReviewScan id={run.id} entries={selection} onClose={() => setReview(false)} />}
    {inventory.isPending && <LinearProgress aria-label="Loading inventory" />}
    <Typography variant="caption" color="text.secondary" sx={{ overflowWrap: "anywhere" }}>{inventory.data?.source}</Typography>
    {data && <>
      <Stack direction="row" gap={1.5} alignItems="center" flexWrap="wrap">
        <Typography fontWeight={700}>{data.files.toLocaleString()} files{query || folder !== undefined || suffix !== null ? " in scan" : ""}</Typography>
        <Tooltip title={data.bytes.toLocaleString() + " bytes"}><Typography>{formatFileSize(data.bytes)}</Typography></Tooltip>
        <Typography variant="body2">{data.folders.toLocaleString()} folders scanned</Typography>
        {data.issues > 0 && <Button color="warning" variant={issues ? "contained" : "outlined"} size="small"
          onClick={() => choose(issues ? "all" : "issues")}>Folder issues ({data.issues})</Button>}
        <TextField label="File type" select size="small" value={issues ? "all" : filter} sx={{ ml: "auto", minWidth: 180 }}
          onChange={event => choose(event.target.value)}>
          <MenuItem value="all">All files</MenuItem>
          {suffix !== null && !data.types.some(t => t.suffix === suffix) && <MenuItem value={filter}>{suffix || "No extension"}</MenuItem>}
          {data.types.map(t => <MenuItem key={t.suffix} value={"type:" + t.suffix}>
            {t.suffix || "No extension"} · {t.files.toLocaleString()} · {formatFileSize(t.bytes)}
          </MenuItem>)}
        </TextField>
      </Stack>
      {analyze && !issues && data.types.length > 0 && <Stack spacing={0.25} aria-label="Space by file type">
        {(data.largest_types ?? data.types.slice(0, 6)).map(t =>
          <Button key={t.suffix} size="small" color="secondary" aria-pressed={suffix === t.suffix} onClick={() => choose(suffix === t.suffix ? "all" : "type:" + t.suffix)}
            sx={{ display: "grid", gridTemplateColumns: "85px 1fr 65px 80px", textTransform: "none", textAlign: "right", gap: 1, py: 0.125 }}>
            <Typography noWrap variant="caption" fontWeight={700}>{t.suffix || "No extension"}</Typography>
            <Box sx={{ bgcolor: "action.hover", borderRadius: 1, overflow: "hidden" }}>
              <Box sx={{ height: 9, bgcolor: "secondary.main", width: `${100 * t.bytes / Math.max(data.bytes, 1)}%` }} />
            </Box>
            <span>{t.files.toLocaleString()}</span><span>{formatFileSize(t.bytes)}</span>
          </Button>)}
      </Stack>}
      {!analyze && data.types.length > 0 && !issues && <Stack direction="row" gap={0.75} flexWrap="wrap" aria-label="Most common file types">
        {data.types.slice(0, 5).map(t => <Button key={t.suffix} size="small" color="secondary" aria-pressed={suffix === t.suffix}
          variant={suffix === t.suffix ? "contained" : "outlined"} sx={{ py: 0.25, textTransform: "none", maxWidth: "100%" }}
          onClick={() => choose(suffix === t.suffix ? "all" : "type:" + t.suffix)}>
          <Box component="span" sx={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {t.suffix || "No extension"} · {t.files.toLocaleString()} · {formatFileSize(t.bytes)}
          </Box>
        </Button>)}
      </Stack>}
      {inventoryWindow.warning}
      <TableContainer {...inventoryWindow.scroll} component={Paper} variant="outlined" sx={{ maxHeight: "51vh" }}>
        <Table stickyHeader size="small" aria-label={issues ? "Folder issues" : "Scanned files"}
          sx={{ "& td, & th": { fontSize: "0.8rem", py: 0.5, px: 1.25 }, "& th": { fontWeight: 700 } }}>
          <TableHead><TableRow>
            {issues ? <><TableCell>Folder</TableCell><TableCell>Issue</TableCell></> :
              <><TableCell padding="checkbox"><Checkbox size="small" sx={{ p: 0.25 }}
                checked={!!checked && checked === visible.length} indeterminate={!!checked && checked < visible.length}
                disabled={!visible.length || (checked !== visible.length && selected.size + visible.length - checked > 500)}
                inputProps={{ "aria-label": "Select scanned files on this page" }}
                onChange={(_, value) => select(visible, value)} /></TableCell><TableCell>File</TableCell><TableCell>Folder</TableCell>{sort("Size", "largest", "smallest")}
                <TableCell>Created</TableCell>{sort("Modified", "newest", "oldest")}</>}
          </TableRow></TableHead>
          <TableBody>
            {inventoryWindow.pages.flatMap(page => page.rows.map(entry => <TableRow data-page={page.offset} key={entry.id} hover sx={{ overflowWrap: "anywhere" }}>
              {"error" in entry ? <><TableCell>{entry.path || "/"}</TableCell><TableCell>{entry.error}</TableCell></> :
                <><TableCell padding="checkbox"><Checkbox size="small" sx={{ p: 0.25 }}
                    checked={selected.has(entry.id)} disabled={!selected.has(entry.id) && selected.size >= 500}
                    inputProps={{ "aria-label": "Select " + [entry.folder, entry.name].filter(Boolean).join("/") }}
                    onChange={(_, value) => select([entry], value)} /></TableCell>
                  <TableCell>{entry.name}</TableCell><TableCell>
                    <Button size="small" color="secondary" title="Show this folder" sx={{ py: 0, px: 0, minWidth: 0, textTransform: "none" }}
                      onClick={() => { setFolder(entry.folder); setPages([0]); }}>{entry.folder || "/"}</Button>
                  </TableCell>
                  <TableCell align="right" sx={{ whiteSpace: "nowrap" }} title={entry.bytes.toLocaleString() + " bytes"}>
                    {formatFileSize(entry.bytes)}
                  </TableCell>
                  <DateCell value={entry.created_ms} /><DateCell value={entry.modified_ms} /></>}
            </TableRow>))}
            {!data.entries.length && <TableRow><TableCell colSpan={issues ? 2 : 6}>
              {issues ? "No folder issues." : active ? "Scanning…" : "No files on this page."}
            </TableCell></TableRow>}
          </TableBody>
        </Table>
      </TableContainer>
      <Stack direction="row" alignItems="center" gap={1}>
        {issues && <Button size="small" onClick={() => choose("all")}>Back to files</Button>}
        {selected.size >= 450 && <Typography variant="caption">Up to 500 files per run</Typography>}
        <Typography variant="caption" sx={{ ml: "auto" }}>Page {trail.length}</Typography>
        <Button size="small" disabled={trail.length < 2} onClick={() => { inventoryWindow.reset(); setPages(trail.slice(0, -1)); }}>Previous</Button>
        <Button size="small" disabled={nextPage === null} onClick={() => { if (nextPage !== null) { inventoryWindow.reset(); setPages([...trail, nextPage]); } }}>Next</Button>
      </Stack>
    </>}
  </Stack>;
}
