import { LibrarySourcePicker } from "../../../components/discovery/SourcePicker";
import { ToolHistory, useRecentView } from "../../../components/discovery/ToolHistory";
import { usePageWindow } from "../../../hooks/usePageWindow";
import { Inspection } from "./Inspection";
import { SqlWorkspace } from "./DatabaseExplorerPage";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import {
  Alert, Box, Button, Chip, IconButton, LinearProgress, List, ListItemButton, ListItemText, MenuItem,
  Paper, Stack, Tab, Tabs, TextField, Tooltip, Typography,
} from "@mui/material";
import { ChevronLeft, ChevronRight, ContentCopy, HelpOutline, Refresh, StorageOutlined } from "@mui/icons-material";

import { getRecords, getRow, getSources, type RecordItem, type RecordKey, type ViewerSources, type ViewerTable } from "../../../api/database";
import { useWorkbenchHome } from "../../../hooks/useWorkbenchHome";
import { recordLink, relatedRows, viewerPath } from "../recordLinks";

const options = { retry: false, gcTime: 0, refetchOnWindowFocus: false } as const;

export function DataViewerPage() {
  const [params, setParams] = useSearchParams();
  const scan = params.get("scan") || undefined;
  const sql = params.get("view") === "sql";
  const [keepEditor, setKeepEditor] = useState(sql);
  const home = useWorkbenchHome();
  const scans = home.data?.scans ?? [];
  const sources = useQuery({ ...options, queryKey: ["viewer-sources", scan], queryFn: ({ signal }) => getSources(scan, signal) });
  const tables = sources.data?.tables;
  const name = params.get("table");
  const local = !scan && sources.data?.backend === "sidecar";
  const mode = sql ? "sql" : !local || params.get("view") === "records" || (!params.has("view") && name)
    ? "records" : params.get("view") === "lineage" ? "lineage" : "documents";
  const file = params.get("file") ?? (name === "documents" ? params.get("file_id") : null);
  const filters = Object.fromEntries([...params].filter(([key]) => !["table", "scan", "view", "file"].includes(key)));
  const table = name ? tables?.find(t => t.name === name) : tables?.[0];
  const snapshot = scans.find(row => row.id === scan);
  useRecentView("viewer", table ? {
    title: sql ? "SQL workspace" : mode === "documents" ? "Documents" : mode === "lineage" ? "Lineage" : table.label, detail: snapshot ? "Scan · " + new Date(snapshot.created_at).toLocaleString() : "Library",
    to: viewerPath + "?" + params.toString(),
  } : undefined);
  const postgres = sources.data?.backend === "postgres";
  return <Stack spacing={1}>
    <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1}>
      <Typography variant="h5" component="h1" fontWeight={700}>Data Viewer</Typography>
      {(scan || scans.length > 0) && <LibrarySourcePicker scans={scans} scan={scan} onChange={next => {
        setKeepEditor(sql);
        setParams({ ...(sql ? { view: "sql" } : {}), ...(next ? { scan: next } : {}) });
      }} />}
      <Tabs textColor="secondary" indicatorColor="secondary" value={mode === "lineage" ? "documents" : mode} variant="scrollable" aria-label="Data Viewer mode" sx={{ minHeight: 36, "& .MuiTab-root": { minHeight: 36, py: 0 } }}
        onChange={(_, mode) => {
          const next = new URLSearchParams(params);
          if (mode === "sql") { next.set("view", "sql"); setKeepEditor(true); }
          else if (mode === "records" && file && local && !name) {
            next.set("table", "documents");
            next.set("file_id", file);
            next.set("view", mode);
          } else next.set("view", mode);
          setParams(next);
        }}>
        {local && <Tab label="Documents" value="documents" onClick={() => {
          if (mode === "lineage") setParams({ view: "documents" });
        }} />}
        <Tab label="Records" value="records" /><Tab label="SQL" value="sql" />
      </Tabs>
      <Typography variant="caption" color="text.secondary">{postgres ? "PostgreSQL" : "SQLite"} · Read only</Typography>
      {(mode === "records" || sql) && <Tooltip title="Records shows stored fields. SQL queries the whole source.">
        <IconButton size="small" aria-label="About Data Viewer"><HelpOutline fontSize="small" /></IconButton>
      </Tooltip>}
      <ToolHistory tool="viewer" />
      <Box sx={{ flex: 1 }} />
      {mode === "records" && tables?.length ? <TextField select size="small" label="Table" value={table?.name ?? ""} sx={{ minWidth: 208 }}
        onChange={e => setParams({ table: e.target.value, ...(scan ? { scan } : {}) })}>
        {tables.map(t => <MenuItem key={t.name} value={t.name}>{t.label} · {t.name}</MenuItem>)}
      </TextField> : null}
    </Stack>
    {local && <Inspection mode={mode} file={file} navigate={(view, id) => setParams({ view, ...(id ? { file: id } : {}) })} />}
    {(sql || keepEditor) && <Box hidden={!sql} key={scan ?? "library"}>
      <SqlWorkspace scan={scan} initialTable={name ?? undefined} />
    </Box>}
    {mode !== "records" ? null : sources.isPending ? <LinearProgress /> : sources.isError ?
      <Alert severity="error" action={<Button onClick={() => void sources.refetch()}>Retry</Button>}>{sources.error.message}</Alert>
      : !table ? <Alert severity="info" action={<Button component={Link} to={viewerPath}>Library</Button>}>
        {postgres && name === "folders" ? "PostgreSQL derives folders from file paths. Inspect Files or Scope products." : "This table is unavailable in the selected source."}
      </Alert> : <Records key={params.toString()} table={table} filters={filters} sources={sources.data} scan={scan} />}
  </Stack>;
}

function Records({ table, filters, sources, scan }: {
  table: ViewerTable; filters: RecordKey; sources: ViewerSources; scan?: string;
}) {
  const [search, setSearch] = useState("");
  const [term, setTerm] = useState("");
  const [offset, setOffset] = useState(0);
  const [selection, setSelection] = useState<RecordItem>();
  useEffect(() => {
    if (term === search.trim()) return;
    const timer = setTimeout(() => {
      setTerm(search.trim());
      setOffset(0);
      setSelection(undefined);
    }, 250);
    return () => clearTimeout(timer);
  }, [search, term]);
  const list = useQuery({ ...options, queryKey: ["viewer-list", table.name, filters, term, offset, scan],
    queryFn: ({ signal }) => getRecords(table.name, filters, term, offset, scan, signal) });
  const page = list.data;
  const records = usePageWindow({
    queryKey: ["viewer-list", table.name, filters, term, scan], start: offset,
    initial: { rows: page?.rows ?? [], next: page?.next ?? null, previous: page?.previous },
    load: (position, signal) => getRecords(table.name, filters, term, position, scan, signal),
  });
  const current = records.pages.flatMap(chunk => chunk.rows).find(item => JSON.stringify(item.key) === JSON.stringify(selection?.key)) ?? selection ?? page?.rows[0];
  const go = (position: number) => { records.reset(); setOffset(position); setSelection(undefined); };
  return <>
    <Stack direction="row" gap={1} flexWrap="wrap" alignItems="center">
      <StorageOutlined fontSize="small" color="action" />
      <Typography variant="body2" color="text.secondary" sx={{ overflowWrap: "anywhere" }}>
        {table.source} · <code>{table.name}</code>
      </Typography>
      {Object.keys(filters).length > 0 &&
        <Button component={Link} to={recordLink(table.name, {}, scan)} size="small" sx={{ textTransform: "none" }}>Clear record filter</Button>}
      <Tooltip title="Refresh records"><IconButton size="small" onClick={() => void list.refetch()}><Refresh fontSize="small" /></IconButton></Tooltip>
    </Stack>
    {Object.keys(filters).length > 0 && <Typography variant="caption" sx={{ overflowWrap: "anywhere" }}>
      {Object.entries(filters).map(([key, value]) => key + " = " + value).join(" · ")}
    </Typography>}
    <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0,1fr)", md: "minmax(250px, 30%) minmax(0,1fr)" }, gap: 1 }}>
      <Paper variant="outlined" sx={{ overflow: "hidden" }}>
        <Box sx={{ p: 1 }}>
          <TextField fullWidth type="search" label="Find by name, path or ID" size="small" value={search}
            inputProps={{ maxLength: 512 }} onChange={e => setSearch(e.target.value)} />
        </Box>
        {list.isFetching && <LinearProgress aria-label="Loading records" />}
        {list.isError && <Alert severity="error">{list.error.message}</Alert>}
        {page && !page.rows.length && <Typography sx={{ p: 1.5 }} variant="body2">No matching records.</Typography>}
        {records.warning}
        <List component="div" role="list" {...records.scroll} dense disablePadding aria-label="Records" sx={{ maxHeight: { xs: "24dvh", md: "max(240px, calc(100dvh - 330px))" }, overflowY: "auto" }}>
          {records.pages.flatMap(chunk => chunk.rows.map(item => <ListItemButton data-page={chunk.offset} key={JSON.stringify(item.key)} selected={item === current}
            aria-current={item === current ? "true" : undefined} onClick={() => setSelection(item)} sx={{ px: 1.25, py: 0.25 }}>
            <ListItemText primary={item.title} secondary={item.hint} primaryTypographyProps={{ noWrap: true, title: item.title }}
              secondaryTypographyProps={{ noWrap: true, title: item.hint, variant: "caption" }} />
          </ListItemButton>))}
        </List>
        {page && <Stack direction="row" alignItems="center" justifyContent="center" gap={1} sx={{ borderTop: 1, borderColor: "divider" }}>
          <IconButton size="small" aria-label="Previous records" disabled={records.previous === null}
            onClick={() => go(records.previous!)}><ChevronLeft /></IconButton>
          <Typography variant="caption">{page.rows.length ? (records.current.offset + 1) + "–" + (records.current.offset + records.current.rows.length) : "0"}</Typography>
          <IconButton size="small" aria-label="Next records" disabled={records.current.next === null}
            onClick={() => go(records.current.next!)}><ChevronRight /></IconButton>
        </Stack>}
      </Paper>
      {current && !list.isFetching && <Inspector key={JSON.stringify(current.key)} table={table} item={current} scan={scan} sources={sources} />}
    </Box>
  </>;
}

function Inspector({ table, item, scan, sources }: {
  table: ViewerTable; item: RecordItem; scan?: string; sources: ViewerSources;
}) {
  const [raw, setRaw] = useState(false);
  const [copy, setCopy] = useState("");
  const row = useQuery({ ...options, queryKey: ["viewer-row", table.name, item.key, scan],
    queryFn: ({ signal }) => getRow(table.name, item.key, scan, signal) });
  const links = relatedRows(sources, table.name, item.key);
  if (row.isPending) return <LinearProgress aria-label="Loading complete row" />;
  if (row.isError) return <Alert severity="error" action={<Button onClick={() => void row.refetch()}>Retry</Button>}>{row.error.message}</Alert>;
  const json = row.data;
  const fields = JSON.parse(json) as Record<string, unknown>;
  async function copyRow() {
    try {
      await navigator.clipboard.writeText(json);
      setCopy("Copied");
    } catch {
      setRaw(true);
      setCopy("Select and copy the JSON below.");
    }
  }
  return <Paper variant="outlined" component="section" aria-label="Record details" sx={{ minWidth: 0, overflow: "hidden" }}>
    <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1} sx={{ px: 1.5, py: 0.75 }}>
      <Typography variant="subtitle1" component="h2" fontWeight={650} noWrap title={item.title} sx={{ flex: "1 1 150px" }}>{item.title}</Typography>
      {copy && <Typography role="status" variant="caption">{copy}</Typography>}
      <Button size="small" aria-pressed={raw} onClick={() => setRaw(!raw)}>{raw ? "Fields" : "JSON"}</Button>
      <Button size="small" variant="outlined" startIcon={<ContentCopy />} onClick={() => void copyRow()}>Copy JSON</Button>
    </Stack>
    {links.length > 0 && <Stack direction="row" alignItems="center" flexWrap="wrap" gap={0.5} sx={{ px: 1.5, pb: 1 }}>
      <Typography variant="caption" color="text.secondary">Related</Typography>
      {sources.backend === "sidecar" && item.key.file_id && <Chip component={Link} clickable size="small" color="secondary" label="Lineage"
        to={viewerPath + "?" + new URLSearchParams({ view: "lineage", file: item.key.file_id })} />}
      {links.map(link => <Chip key={link.table} component={Link} clickable size="small" variant="outlined"
        label={link.label} to={recordLink(link.table, link.filters, scan)} />)}
    </Stack>}
    <Box sx={{ maxHeight: "max(320px, calc(100dvh - 335px))", overflow: "auto",
      fontFamily: "monospace", fontSize: 13, overflowWrap: "anywhere", whiteSpace: "pre-wrap" }}>
      {raw ? <Box component="pre" sx={{ m: 0, p: 1.5, whiteSpace: "inherit" }}>{json}</Box>
        : <Box component="dl" sx={{ m: 0 }}>
          {Object.entries(fields).map(([key, value]) => <Box key={key} sx={{ display: "grid",
            gridTemplateColumns: { xs: "1fr", sm: "minmax(120px, 28%) minmax(0,1fr)" }, borderTop: 1, borderColor: "divider" }}>
            <Box component="dt" sx={{ p: 1, bgcolor: "action.hover", fontWeight: 600 }}>{key}</Box>
            <Box component="dd" sx={{ p: 1, m: 0, maxHeight: 320, overflow: "auto", wordBreak: "break-word" }}>
              {fieldValue(key, value)}
            </Box>
          </Box>)}
        </Box>}
    </Box>
  </Paper>;
}

function fieldValue(key: string, value: unknown) {
  if (value === null) return <i>null</i>;
  if (typeof value !== "string" || value === "") return JSON.stringify(value, null, 2);
  if (key === "manifest" || key === "chunking_json") {
    try {
      return JSON.stringify(JSON.parse(value), null, 2);
    } catch {
      // A malformed saved value is useful diagnostic information too.
    }
  }
  return value;
}
