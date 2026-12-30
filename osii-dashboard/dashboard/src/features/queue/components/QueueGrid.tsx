import type { usePageWindow } from "../../../hooks/usePageWindow";
import {
  Box, Button, Checkbox, IconButton, Paper, Stack, Table, TableBody, TableCell, TableContainer,
  TableHead, TablePagination, TableRow, TableSortLabel, Tooltip, Typography,
} from "@mui/material";
import MoreHoriz from "@mui/icons-material/MoreHoriz";
import DescriptionOutlined from "@mui/icons-material/DescriptionOutlined";
import FolderOutlined from "@mui/icons-material/FolderOutlined";
import CollectionsBookmarkOutlined from "@mui/icons-material/CollectionsBookmarkOutlined";
import AccountBalanceOutlined from "@mui/icons-material/AccountBalanceOutlined";
import { PageJump } from "./PageJump";
import { Link, useLocation } from "react-router-dom";
import { queueStages, type QueueFilters, type QueueRow, type QueueStage } from "../../../api/queue";
import { buildRunRoute } from "../../../utils/routes";
import { QueueStageMark, QueueStatus, stageTitles } from "./QueueStatus";

const kinds = { object: "File", folder: "Folder", collection: "Collection", root: "Library" };
const scopeIcons = { object: DescriptionOutlined, folder: FolderOutlined, collection: CollectionsBookmarkOutlined, root: AccountBalanceOutlined };
const scopeColors = { object: "text.secondary", folder: "warning.dark", collection: "secondary.main", root: "info.main" };
const shortTitles = { scan: "Scan", extraction: "Extract", synthesis: stageTitles.synthesis, enrichment: "Enrich", analysis: "Analyze", embedding: "Embed" };
const columns = [
  ["target", "File or scope"], ["status", "Disposition"], ["tool", "Process"],
  ...queueStages.map(stage => [stage, stageTitles[stage]] as const), ["updated", "Updated"],
] as const;
const dateFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const checkbox = { p: 0.375, verticalAlign: "middle", "& svg": { fontSize: 18 } };
const pinned = { position: "sticky", zIndex: 1, bgcolor: "background.paper" } as const;

export function QueueGrid({ showScan, window, total, filters, fetching, selected, activeId, canSelect, onSelect, onActions, onResume,
  resuming, onChange, onReset, onRequeue, onClear, empty }: {
  showScan: boolean;
  window: ReturnType<typeof usePageWindow<QueueRow>>;
  total: number;
  filters: QueueFilters;
  fetching: boolean;
  selected: ReadonlyMap<string, string>;
  activeId: string | null;
  canSelect: (row: QueueRow) => boolean;
  onSelect: (rows: QueueRow[], checked: boolean) => void;
  onActions: (row: QueueRow, anchor: HTMLElement) => void;
  onResume: (row: QueueRow) => void;
  resuming: boolean;
  onChange: (change: Partial<QueueFilters>) => void;
  onReset: () => void;
  onRequeue: () => void;
  onClear: () => void;
  empty: "loading" | "error" | "filtered" | "new";
}) {
  const { search: queueSearch } = useLocation();
  const go = (offset: number) => { window.reset(); onChange({ offset }); };
  const steps = queueStages.filter(stage => stage !== "scan" || showScan);
  const rows = window.pages.flatMap(page => page.rows.map(row => ({ row, offset: page.offset })));
  const candidates = window.current.rows.filter(canSelect);
  const checked = candidates.filter(row => row.path && selected.has(row.path)).length;
  const page = Math.min(Math.floor(window.current.offset / filters.limit), Math.max(0, Math.ceil(total / filters.limit) - 1));
  return <Paper variant="outlined" sx={{ display: "flex", flexDirection: "column", flex: 1, minHeight: 0, overflow: "hidden" }}>
    <TableContainer {...window.scroll} sx={{ flex: 1, minHeight: 0, overflow: "auto", containerType: "inline-size" }} aria-busy={fetching}>
      <Table size="small" stickyHeader aria-label="Processing queue" sx={{
        minWidth: showScan ? 965 : 910, tableLayout: "fixed", borderCollapse: "separate",
        "& thead th": { backgroundColor: "background.paper", fontWeight: 700, whiteSpace: "nowrap",
          fontSize: "0.76rem", height: 32, borderBottomWidth: 2 },
        "& td, & th": { px: 0.75, py: 0, height: 27, verticalAlign: "middle", borderColor: "divider" },
        "& .check": { px: 0, ...pinned, left: 0 },
        "& .target": { ...pinned, left: 32, borderRight: 1, borderColor: "divider" },
        "& thead .check, & thead .target": { zIndex: 3 },
        "& tbody tr:hover .check, & tbody tr:hover .target": { backgroundImage: "linear-gradient(var(--hover), var(--hover))" },
        "& tbody tr.Mui-selected .check, & tbody tr.Mui-selected .target": { backgroundImage: "linear-gradient(var(--selected), var(--selected))" },
        "--hover": theme => theme.palette.action.hover, "--selected": theme => theme.palette.action.selected,
        "& .step": { px: 0, textAlign: "center" },
        "& .step .MuiTableSortLabel-icon": { position: "absolute", right: -12, mx: 0, fontSize: 13 },
        "& .step .MuiTableSortLabel-root": { fontSize: "0.7rem", "&.Mui-active": { mr: "10px" } },
        "& .full": { display: "none" },
        "& .process": { width: "clamp(152px, 18cqw, 238px)" },
        "& .stepCol": { width: 61 },
        "& .stepCol.scan": { width: 46 },
        "& .stepCol.synthesis": { width: 72 },
        "@container (min-width: 1200px)": {
          "& .short": { display: "none" }, "& .full": { display: "inline" },
          "& .stepCol.scan": { width: 110 },
          "& .stepCol, & .stepCol.synthesis": { width: 86 },
          "& .step .MuiTableSortLabel-root": { fontSize: "0.74rem" },
        },
        "@container (max-width: 600px)": { "& .process": { width: 158 } },
      }}>
        <colgroup>
          <col style={{ width: 32 }} /><col /><col style={{ width: 142 }} /><col className="process" />
          {steps.map(stage => <col key={stage} className={"stepCol " + stage} />)}
          <col style={{ width: 114 }} />
        </colgroup>
        <TableHead>
          <TableRow>
            <TableCell className="check" padding="none" align="center">
              <Checkbox size="small" sx={checkbox} checked={checked > 0 && checked === candidates.length}
                indeterminate={checked > 0 && checked < candidates.length} disabled={fetching || !candidates.length}
                inputProps={{ "aria-label": "Select files on this page" }} onChange={(_, value) => onSelect(candidates, value)} />
            </TableCell>
            {columns.filter(([key]) => key !== "scan" || showScan).map(([key, label]) => {
              const sorted = filters.sort === key;
              const step = key in shortTitles;
              return <TableCell key={key} className={step ? "step" : key} aria-label={label}
                sortDirection={sorted ? filters.descending ? "desc" : "asc" : false}>
                <TableSortLabel active={sorted} direction={filters.descending && sorted ? "desc" : "asc"} aria-label={label}
                  hideSortIcon={step} title={label}
                  onClick={() => onChange({ sort: key, descending: sorted ? !filters.descending : key === "updated", offset: 0 })}>
                  {step ? <><span className="short">{shortTitles[key as QueueStage]}</span><span className="full">{label}</span></> : label}
                </TableSortLabel>
              </TableCell>;
            })}
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map(({ row, offset }) => {
            const search = new URLSearchParams(queueSearch);
            if (offset) search.set("offset", String(offset)); else search.delete("offset");
            const back = search.size ? "?" + search : "";
            const selectable = canSelect(row);
            const selectedRow = Boolean(selectable && row.path && selected.has(row.path));
            const active = activeId === row.id;
            const updated = new Date(row.updated_at);
            const KindIcon = scopeIcons[row.kind];
            return <TableRow hover key={offset + "/" + row.id} data-page={offset} selected={selectedRow || active}>
              <TableCell className="check" padding="none" align="center">
                {row.kind === "object" && row.path && <Checkbox size="small" sx={checkbox} checked={selectedRow} disabled={fetching || !selectable}
                  onChange={(_, value) => onSelect([row], value)} inputProps={{ "aria-label": `Select ${row.target}` }} />}
              </TableCell>
              <TableCell className="target" component="th" scope="row">
                <Stack direction="row" alignItems="center" gap={0.5} minWidth={0}>
                  <Tooltip title={kinds[row.kind]} disableInteractive>
                    <KindIcon titleAccess={kinds[row.kind]} sx={{ fontSize: 17, color: scopeColors[row.kind] }} />
                  </Tooltip>
                  <Tooltip title={`Open run · ${row.location || row.target}`} describeChild disableInteractive>
                    <Box component={Link} state={{ queueSearch: back }} to={buildRunRoute(row.run_id)} sx={{ color: "secondary.dark", fontWeight: 550, fontSize: "0.79rem",
                      overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", textDecoration: "none", "&:hover": { textDecoration: "underline" } }}>
                      {row.target}
                    </Box>
                  </Tooltip>
                  {row.attempts && row.group && <Tooltip title="Show earlier attempts for this target and process" describeChild>
                    <Button size="small" color="secondary" sx={{ py: 0, px: 0.5, minWidth: "auto", whiteSpace: "nowrap", fontSize: "0.7rem" }}
                      aria-label={`Show ${row.attempts} runs for ${row.target} · ${row.tool}`}
                      onClick={() => onChange({ view: "history", group: row.group, disposition: "all", sort: "work" })}>
                      {row.attempts} runs
                    </Button>
                  </Tooltip>}
                  <Tooltip title="Actions and run details" describeChild disableInteractive>
                    <IconButton size="small" color="secondary" aria-label={`Actions for ${row.target}`} aria-expanded={active}
                      aria-controls={active ? "queue-row-actions" : undefined} disabled={fetching}
                      onClick={event => onActions(row, event.currentTarget)} sx={{ ml: "auto", p: 0.4 }}>
                      <MoreHoriz sx={{ fontSize: 18 }} />
                    </IconButton>
                  </Tooltip>
                </Stack>
              </TableCell>
              <TableCell><Stack direction="row" alignItems="center" gap={0.5}>
                {["partial", "error", "blocked"].includes(row.status) ?
                  <Tooltip title="Open run and diagnostics" describeChild disableInteractive>
                    <Box component={Link} state={{ queueSearch: back }} to={buildRunRoute(row.run_id)} sx={{ textDecoration: "none", "& .MuiChip-root": { cursor: "pointer" } }}>
                      <QueueStatus status={row.status} />
                    </Box>
                  </Tooltip> : <QueueStatus status={row.status} />}
                {row.status === "paused" && row.controls.includes("resume") && <Button size="small" color="secondary" disabled={fetching || resuming}
                  aria-label={`Resume run for ${row.target}`} onClick={() => onResume(row)} sx={{ minWidth: 0, py: 0, px: 0.25, fontSize: "0.74rem" }}>
                  Resume
                </Button>}
              </Stack></TableCell>
              <TableCell><Typography variant="caption" component="div" noWrap title={[row.tool, row.tool_id].filter(Boolean).join(" · ")}>
                {row.tool}{row.stages.scan && row.file_count != null ? ` · ${row.file_count.toLocaleString()} files` : ""}
              </Typography></TableCell>
              {steps.map(stage => <TableCell key={stage} className="step" sx={{ bgcolor: filters.stage === stage ? "action.hover" : undefined }}>
                <QueueStageMark stage={stage} step={row.stages[stage]} />
              </TableCell>)}
              <TableCell><Typography variant="caption" component="div" noWrap title={updated.toLocaleString()}>
                {Number.isNaN(updated.getTime()) ? "—" : dateFormat.format(updated)}
              </Typography></TableCell>
            </TableRow>;
          })}
        </TableBody>
      </Table>
      {!rows.length && empty !== "loading" && empty !== "error" && <Stack spacing={1} alignItems="center" sx={{ position: "sticky", left: 0, py: 4 }}>
        <Typography variant="body2" color="text.secondary">{empty === "filtered" ? "No work matches these filters." : "No runs in this library yet."}</Typography>
        {empty === "filtered" ? <Button size="small" onClick={onReset}>Reset filters</Button>
          : <Button size="small" component={Link} to="/intake">Add files</Button>}
      </Stack>}
    </TableContainer>
    <Stack direction="row" alignItems="center" flexWrap="wrap" sx={{ flexShrink: 0, borderTop: 1, borderColor: "divider" }}>
      {selected.size > 0 && <Stack direction="row" gap={0.75} sx={{ pl: 1, py: 0.5 }}>
        <Button size="small" variant="contained" color="secondary" sx={{ py: 0 }} onClick={onRequeue}>Requeue {selected.size} {selected.size === 1 ? "file" : "files"}</Button>
        <Button size="small" sx={{ py: 0 }} onClick={onClear}>Clear selection</Button>
      </Stack>}
      <Box sx={{ ml: "auto", mr: 2 }}>
        <PageJump label="Queue page" offset={window.current.offset} limit={filters.limit} total={total} disabled={fetching}
          go={go} />
      </Box>
      <TablePagination component="div" count={total} page={page} rowsPerPage={filters.limit} rowsPerPageOptions={[25, 50, 100]}
        labelRowsPerPage="Rows" labelDisplayedRows={({ from, to, count }) => `${from.toLocaleString()}–${to.toLocaleString()} / ${count.toLocaleString()}`}
        sx={{ "& .MuiTablePagination-toolbar": { minHeight: 32, px: 0.5 },
          "& .MuiTablePagination-actions": { ml: 0.5 }, "& .MuiIconButton-root": { p: 0.5 },
          "& .MuiTablePagination-displayedRows, & .MuiTablePagination-selectLabel": { fontSize: "0.75rem" },
        }}
        onPageChange={(_, next) => go(next * filters.limit)}
        onRowsPerPageChange={event => onChange({ limit: Number(event.target.value), offset: 0 })} />
    </Stack>
  </Paper>;
}
