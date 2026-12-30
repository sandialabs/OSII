import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Alert, Box, Button, Checkbox, Chip, IconButton, LinearProgress, ListSubheader, MenuItem, Paper, Stack, Table, TableBody,
  TableCell, TableContainer, TableHead, TableRow, TableSortLabel, TextField, Tooltip, Typography,
} from "@mui/material";
import { ArrowBack, HelpOutline, Refresh, Tune, CheckCircleOutline, ManageSearch, Code, ChevronRight } from "@mui/icons-material";
import { documents, refreshSnapshot, selectMatching, type Filters } from "../../../api/inspection";
import { libraryId } from "../../../api/librarySession";
import { ProcessingOptions } from "../../../components/discovery/ProcessingOptions";
import { usePageWindow } from "../../../hooks/usePageWindow";
import { friendly, missingText, suggestion, summaryLabel, textLabel } from "./inspectionLabels";
import { IndexSelection, SummaryAction } from "./DocumentOverview";
import { DocumentLineage } from "./DocumentLineage";

const initial: Filters = { search: "", method: "", index: "", state: "", sort: "filename", desc: "false" };
const states: Record<string, string> = {
  excerpt: "Excerpt only", metadata_review: "Review metadata",
  no_text: "No saved text", alternatives: "Multiple text versions", no_summary: "No summary",
  protected: "Protected summary", missing_run: "Missing run link", changed: "Changed or flagged inputs",
  failed: "Past failures", no_index: "No mapped chunks",
};
const quick = [["", "All"], ["no_text", "No text"], ["no_summary", "No summary"], ["excerpt", "Excerpt only"],
  ["no_index", "Not indexed"], ["changed", "Review changes"]];
const satisfied: Record<string, string> = { no_text: "Text saved", no_summary: "Summaries saved", no_index: "Indexed" };
const simple = [["filename", "Document"], ["extractor", "Text"], ["summary_processor", "Summary"],
  ["indexes", "Search index"], ["", "Next step"]];
const technicalColumns = [
  ["filename", "Document"], ["extractor", "Primary text"], ["summary_processor", "Summary"],
  ["products", "Products"], ["revisions", "Revisions"], ["chunks", "Chunks"], ["runs", "Runs"],
];
const count = (n: number) => n.toLocaleString();
type Props = {
  mode: string; file: string | null;
  navigate: (mode: string, id?: string) => void;
};

export function Inspection(props: Props) {
  return <Workspace key={libraryId()} {...props} />;
}

function Workspace({ mode, file, navigate }: Props) {
  const [help, explain] = useState(false);
  const [more, expand] = useState(false);
  const [technical, showTechnical] = useState(false);
  const [filters, set] = useState(initial);
  const [search, type] = useState("");
  const [ids, select] = useState<string[]>([]);
  const [loaded, keep] = useState(false);
  const [generation, reset] = useState(0);
  const visible = mode === "documents" || mode === "lineage";
  const details = mode === "lineage" && !!file;
  const browsing = visible && !details;
  useEffect(() => { if (browsing) keep(true); }, [browsing]);
  const rebuild = useMutation({ mutationFn: refreshSnapshot, onSuccess: () => {
    reset(n => n + 1);
    select([]);
  } });
  const all = useMutation({ mutationFn: (stamp: string) => selectMatching(filters, stamp),
    onSuccess: result => select(result.file_ids) });
  function change(next: Partial<Filters>) {
    if (!next.sort) select([]);
    all.reset();
    set(previous => ({ ...previous, ...next }));
  }
  useEffect(() => {
    if (search.trim() === filters.search) return;
    const timer = setTimeout(() => change({ search: search.trim() }), 220);
    return () => clearTimeout(timer);
  }, [search, filters.search]);
  const key = ["inspection", libraryId(), generation, filters];
  const query = useQuery({
    queryKey: key, enabled: browsing, gcTime: 0, retry: false, staleTime: Infinity, refetchOnWindowFocus: false,
    queryFn: ({ signal }) => documents(filters, 0, signal),
  });
  const page = query.data;
  const windowed = usePageWindow({
    queryKey: [...key, page?.as_of], start: 0, disabled: !browsing || !page,
    initial: { rows: page?.rows ?? [], next: page?.next ?? null },
    load: async (offset, signal) => {
      const next = await documents(filters, offset, signal);
      if (page?.as_of !== next.as_of) throw new Error("Snapshot changed. Refresh Documents.");
      return next;
    },
  });
  const products = page?.products ?? [];
  const pending = all.isPending || rebuild.isPending;
  const rows = windowed.current.rows;
  const indexKnown = !page?.indexes.some(i => !i.readable);
  const metadataOnly = filters.state === "metadata_review" || (filters.state === "changed" &&
    !!page?.overview?.changed && page.overview.changed === page.overview.metadata_review);
  const extra = !!(filters.index || filters.method || !quick.some(([key]) => key === filters.state));
  const selected = new Set(ids);
  const checked = rows.filter(row => selected.has(row.file_id)).length;
  function toggle(keys: string[], on: boolean) {
    const values = new Set(ids);
    keys.forEach(id => on ? values.add(id) : values.delete(id));
    select([...values]);
  }
  const refresh = <Tooltip title="Refresh from stored records and clear selection">
    <span><IconButton size="small" aria-label="Refresh inspection" disabled={pending}
      onClick={() => rebuild.mutate()}><Refresh fontSize="small" /></IconButton></span>
  </Tooltip>;
  return <Box hidden={!visible} sx={{ minWidth: 0, "& .MuiButton-root": { textTransform: "none", color: "secondary.main" },
    "& a": { color: "secondary.main" } }}>
    {rebuild.isPending && <LinearProgress aria-label="Refreshing inspection" />}
    {rebuild.error && <Alert severity="error">{rebuild.error.message}</Alert>}
    {details && <DocumentLineage key={file} file={file} generation={generation} controls={<>
      <Button size="small" startIcon={<ArrowBack />} onClick={() => navigate("documents", file)}>Documents</Button>
      {refresh}
    </>} />}
    {(browsing || loaded) && <Box hidden={!browsing}>
      {mode === "lineage" && !file && <Alert severity="info">Choose a document to trace its processing history.</Alert>}
      <Stack direction="row" gap={0.75} alignItems="center" flexWrap="wrap">
        <TextField type="search" label="Find a file" size="small" value={search} disabled={pending}
          placeholder="File name, path or ID" inputProps={{ maxLength: 512 }} onChange={e => type(e.target.value)} sx={{ flex: "1 1 185px" }} />
        <Button size="small" startIcon={<Tune />} aria-expanded={more} onClick={() => expand(!more)}>
          Filters{extra ? " •" : ""}
        </Button>
        <Button size="small" startIcon={<Code />} aria-pressed={technical} variant={technical ? "outlined" : "text"}
          onClick={() => { showTechnical(!technical); change({ sort: "filename", desc: "false" }); }}>
          {technical ? "Simple view" : "Technical details"}
        </Button>
        {refresh}
        <IconButton size="small" aria-expanded={help} aria-label="About document coverage" onClick={() => explain(!help)}>
          <HelpOutline fontSize="small" />
        </IconButton>
        {(search || filters.method || filters.state || filters.index) &&
          <Button size="small" disabled={pending} onClick={() => { type(""); change(initial); }}>Reset</Button>}
      </Stack>
      {more && <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap" sx={{ mt: 1 }}>
        <TextField select label="Coverage" size="small" value={filters.state} disabled={pending}
          onChange={e => change({ state: e.target.value })} sx={{ width: 202 }}>
          <MenuItem value="">All files</MenuItem>
          {filters.state.includes(":") && !products.includes(filters.state.split(":")[1]) &&
            <MenuItem value={filters.state} disabled>{filters.state}</MenuItem>}
          {Object.entries(states).map(([value, label]) => <MenuItem key={value} value={value}>{label}</MenuItem>)}
          {products.length > 0 && <ListSubheader>With product</ListSubheader>}
          {products.map(p => <MenuItem key={p} value={"with:" + p}>With {p.replace(/_/g, " ")}</MenuItem>)}
          {products.length > 0 && <ListSubheader>Without product</ListSubheader>}
          {products.filter(p => p !== "summary").map(p => <MenuItem key={"no-" + p}
            value={"without:" + p}>Without {p.replace(/_/g, " ")}</MenuItem>)}
        </TextField>
        <TextField select size="small" label="Processor or model" value={filters.method} disabled={pending}
          onChange={e => change({ method: e.target.value })} sx={{ width: 207 }}>
          <MenuItem value="">Any current result</MenuItem>
          {[...new Set([...(page?.methods ?? []), ...(filters.method ? [filters.method] : [])])].map(m =>
            <MenuItem key={m} value={m}>{m}</MenuItem>)}
        </TextField>
        {(!!page?.indexes.length || filters.index) && <TextField select size="small" label="Missing from index"
          value={filters.index} onChange={e => change({ index: e.target.value })} disabled={pending} sx={{ width: 185 }}>
          <MenuItem value="">Any index status</MenuItem>
          {filters.index && !page?.indexes.some(i => i.index_id === filters.index) &&
            <MenuItem value={filters.index} disabled>Selected index</MenuItem>}
          {page?.indexes.map(i => <MenuItem value={i.index_id} key={i.index_id} disabled={!i.readable}>{i.model} · {i.provider}</MenuItem>)}
        </TextField>}
      </Stack>}
      {!more && extra && <Stack direction="row" flexWrap="wrap" gap={0.5} mt={0.5}>
        {filters.method && <Chip size="small" label={filters.method} onDelete={() => change({ method: "" })} />}
        {filters.index && <Chip size="small" label={"Missing from " + (page?.indexes.find(i => i.index_id === filters.index)?.model || "index")}
          onDelete={() => change({ index: "" })} />}
        {!quick.some(([key]) => key === filters.state) && <Chip size="small"
          label={states[filters.state] ?? filters.state.replace(":", " ").replace(/_/g, " ")} onDelete={() => change({ state: "" })} />}
      </Stack>}
      {help && <Alert severity="info">
        <strong>Open a file name</strong> for saved results and processing history. Select files to try another processor.
        Counts cover all matches and can overlap. Indexed means at least one index has saved passages.
        Review changes flags older inputs. Technical details includes past failures, even after a successful retry.
        Refresh after a run. Filtering or refreshing clears selections.
      </Alert>}
      {query.error && <Alert severity="error" action={<Button onClick={() => void query.refetch()}>Retry</Button>}>{query.error.message}</Alert>}
      {all.error && <Alert severity="error">{all.error.message}</Alert>}
      {page?.warnings.map(w => <Alert key={w} severity="warning">{w}</Alert>)}
      {(query.isFetching || all.isPending) && <LinearProgress aria-label="Reading document coverage" />}
      {page?.overview && <Stack role="group" aria-label="Filter by result" direction="row" alignItems="center" flexWrap="wrap" gap={0.5} mt={0.75}>
        {quick.map(([key, name]) => {
          const n = page.overview?.[key || "total"];
          const active = key === filters.state;
          if (n == null || (!n && !active && (key === "excerpt" || key === "changed"))) return null;
          if (n === 0 && !active && satisfied[key]) {
            if (!page.overview?.total || page.warnings.length) return null;
            return <Stack key={key} direction="row" alignItems="center" gap={0.5} px={1}>
              <CheckCircleOutline color="success" sx={{ fontSize: 16 }} />
              <Typography variant="body2">{satisfied[key]}</Typography>
            </Stack>;
          }
          return <Button size="small" key={name} disabled={pending || (!n && !active && !!key)}
            aria-pressed={active} onClick={() => change({ state: key })}
            sx={{ minWidth: 0, px: 1, py: 0.35, bgcolor: active ? "action.selected" : undefined,
              fontWeight: active ? 750 : 500, "&.Mui-disabled": { color: "text.secondary" } }}>
            {key === "changed" && n > 0 && n === page.overview?.metadata_review ? "Review metadata" : name}
            <Box component="span" ml={0.75} fontWeight={750}>{count(n)}</Box>
          </Button>;
        })}
      </Stack>}
      {page && <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap" minHeight={36}>
        <Typography variant="body2" fontWeight={700}>{count(page.total)} {page.total === 1 ? "document" : "documents"}</Typography>
        {page.total > 0 && ids.length < page.total && (page.total <= page.selection_limit ?
          <Button size="small" disabled={pending || search.trim() !== filters.search}
            onClick={() => all.mutate(page.as_of)}>Select all {count(page.total)} matching</Button>
          : <Typography variant="caption">Narrow to {count(page.selection_limit)} to select all</Typography>)}
        {ids.length > 0 && <>
          <Chip size="small" color="secondary" label={count(ids.length) + " selected"} onDelete={() => select([])} />
          {["no_summary", "excerpt"].includes(filters.state) &&
            <SummaryAction ids={ids} label={count(ids.length) + " selected"} excerpt={filters.state === "excerpt"} />}
          {metadataOnly && <ProcessingOptions label={count(ids.length) + " selected"} fileIds={ids}
            outcome="document_metadata" initialMode="refresh" buttonLabel="Suggest metadata" />}
          {filters.state === "no_text" && <ProcessingOptions label={count(ids.length) + " selected"} fileIds={ids}
            outcome="text" buttonLabel="Choose reader" />}
          {filters.state === "no_index" && <IndexSelection key={ids.join(",")} ids={ids} />}
          <ProcessingOptions label={"Data Viewer · " + count(ids.length) + " selected"} fileIds={ids} />
        </>}
        <Typography sx={{ ml: "auto" }} color="text.secondary" variant="caption">Updated {new Date(page.as_of).toLocaleTimeString()}</Typography>
      </Stack>}
      {windowed.warning}
      {page && (page.total === 0 ? <Alert severity="info">No matching documents.</Alert> :
        <TableContainer component={Paper} variant="outlined" {...windowed.scroll} sx={{ maxHeight: "max(300px, calc(100dvh - 288px))" }}>
          <Table size="small" stickyHeader aria-label="Document coverage"
            sx={{ "& th, & td": { px: 1, py: 0.55, fontSize: 13 }, "& th": { fontWeight: 700, whiteSpace: "nowrap" },
              "& td": { overflowWrap: "anywhere", maxWidth: 220 }, "& .MuiCheckbox-root": { p: 0.25 } }}>
            <TableHead><TableRow>
              <TableCell padding="checkbox"><Checkbox size="small" inputProps={{ "aria-label": "Select current 50-row page" }}
                checked={!!rows.length && checked === rows.length} indeterminate={checked > 0 && checked < rows.length}
                disabled={pending} onChange={(_, on) => toggle(rows.map(row => row.file_id), on)} /></TableCell>
              {(technical ? technicalColumns : simple).map(([field, label], i) => <TableCell key={label} align={technical && i > 2 ? "right" : "left"}>
                {field ?
                <TableSortLabel active={filters.sort === field} direction={filters.sort === field && filters.desc === "true" ? "desc" : "asc"}
                  onClick={() => change({ sort: field, desc: String(filters.sort === field && filters.desc !== "true") })}>{label}</TableSortLabel> : label}
              </TableCell>)}
            </TableRow></TableHead>
            <TableBody>
              {windowed.pages.flatMap(chunk => chunk.rows.map(row => {
                const next = suggestion(row, indexKnown);
                const view = () => navigate("lineage", row.file_id);
                const alternate = row.alternate_readers?.find(r => friendly(r).includes("OCR"));
                return <TableRow key={row.file_id} data-page={chunk.offset}
                hover selected={selected.has(row.file_id)}>
                <TableCell padding="checkbox"><Checkbox size="small" inputProps={{ "aria-label": "Select " + row.source_relpath }}
                  disabled={pending} checked={selected.has(row.file_id)} onChange={(_, on) => toggle([row.file_id], on)} /></TableCell>
                <TableCell sx={{ minWidth: 165 }}>
                  <Button size="small" sx={{ p: 0, minWidth: 0, textAlign: "left", lineHeight: 1.35, fontWeight: 700 }}
                    title={row.source_relpath} onClick={view}>{row.filename || row.source_relpath || "Untitled"}</Button>
                  {technical && !!(row.changed_inputs || row.flagged) && <Typography display="block" color="warning.main" variant="caption">Review inputs</Typography>}
                </TableCell>
                {technical ? <>
                <TableCell>{row.edited ? "Edited" : row.extractor ?? (row.primary_id ? "Unknown" : "—")}
                  {row.text_versions > 1 && <Typography variant="caption" color="text.secondary" display="block">{row.text_versions} versions</Typography>}
                </TableCell>
                <TableCell>{row.summary_origin === "human" ? "Protected edit" : row.summary_model || row.summary_processor || row.summary_origin || "—"}</TableCell>
                <TableCell align="right">{count(row.products)}</TableCell><TableCell align="right">{count(row.revisions)}</TableCell>
                <TableCell align="right" title={row.indexes + " mapped indexes"}>{count(row.chunks)}</TableCell>
                <TableCell align="right">{count(row.runs)}{!!row.failures &&
                  <Typography display="block" color="warning.main" variant="caption">{row.failures} issues</Typography>}
                </TableCell>
                </> : <>
                  <TableCell>{textLabel(row)}{alternate && !row.page_ocr_count && !friendly(row.extractor).includes("OCR")
                    ? " · OCR alternate" : !row.page_ocr_count && row.text_versions > 1 ? " · " + row.text_versions + " versions" : ""}</TableCell>
                  <TableCell>{summaryLabel(row)}</TableCell>
                  <TableCell><Stack direction="row" alignItems="center" gap={0.5}>
                    {row.indexes > 0 ? <><CheckCircleOutline color="success" sx={{ fontSize: 16 }} />Indexed</>
                      : indexKnown ? (missingText(row) ? "Needs text" : "Not indexed") : "Unknown"}
                  </Stack></TableCell>
                  <TableCell>{next ? <Button size="small" endIcon={<ChevronRight />} onClick={view}
                    sx={{ p: 0, textAlign: "left", justifyContent: "start", lineHeight: 1.3 }}>{next}</Button>
                    : <Tooltip title="View saved results and processing options"><IconButton size="small"
                      aria-label={"View results for " + row.filename} sx={{ p: 0 }} onClick={view}><ManageSearch fontSize="small" /></IconButton></Tooltip>}
                  </TableCell>
                </>}
              </TableRow>}))}
            </TableBody>
          </Table>
        </TableContainer>)}
    </Box>}
  </Box>;
}
