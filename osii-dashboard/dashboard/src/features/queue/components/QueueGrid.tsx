import {
  Box, Button, Checkbox, Chip, Paper, Stack, Table, TableBody, TableCell, TableContainer,
  TableHead, TablePagination, TableRow, TableSortLabel, Tooltip, Typography,
} from "@mui/material";
import AccountTreeOutlined from "@mui/icons-material/AccountTreeOutlined";
import { Link } from "react-router-dom";
import { queueStages, type QueueFilters, type QueueRow } from "../../../api/queue";
import { processingStatus } from "../../../domain/processingRun";
import { buildRunRoute } from "../../../utils/routes";

const titles = { extraction: "Extraction", synthesis: "Synthesis", enrichment: "Enrichment", embedding: "Embeddings" };
const kinds = { object: "File", folder: "Folder", collection: "Collection", root: "Library" };
const columns = [
  ["target", "File or scope"], ["status", "Disposition"], ["tool", "Process"],
  ...queueStages.map(stage => [stage, titles[stage]] as const), ["updated", "Updated"],
] as const;
const dateFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const checkbox = { p: 0.375, verticalAlign: "middle", "& svg": { fontSize: 18 } };

function StatusCell({ status, processor, disposition }: { status?: string; processor?: string | null; disposition?: boolean }) {
  if (!status) return <Box component="span" sx={{ color: "text.secondary" }} aria-label="Not run">—</Box>;
  const color = status === "done" || status === "reused" ? "success"
    : status === "error" ? "error"
    : ["partial", "blocked", "paused", "metadata_only"].includes(status) ? "warning"
    : ["running", "queued", "pending", "pausing"].includes(status) ? "info" : "default";
  const label = status === "blocked" ? "Blocked" : !disposition && status === "done" ? "Done"
    : !disposition && status === "partial" ? "Issues" : processingStatus(status);
  return <Tooltip title={processor ?? ""} describeChild disableInteractive><Chip size="small" color={color}
    variant={color === "default" ? "outlined" : "filled"} label={label}
    sx={{ height: 18, fontSize: "0.7rem", "& .MuiChip-label": { px: 0.625 },
      ...(status === "paused" && { bgcolor: "#ffe0b2", color: "#663200" }) }} /></Tooltip>;
}

export function QueueGrid({ rows, total, filters, fetching, selected, activeId, canSelect, onSelect, onActions, onResume, resuming, onChange }: {
  rows: QueueRow[];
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
}) {
  const candidates = rows.filter(canSelect);
  const checked = candidates.filter(row => row.path && selected.has(row.path)).length;
  const page = Math.min(Math.floor(filters.offset / filters.limit), Math.max(0, Math.ceil(total / filters.limit) - 1));
  return <Paper variant="outlined" sx={{ display: "flex", flexDirection: "column", flex: 1, minHeight: 0, overflow: "hidden" }}>
    <TableContainer sx={{ flex: 1, minHeight: 0, overflow: "auto" }} aria-busy={fetching}>
      <Table size="small" stickyHeader aria-label="Processing queue" sx={{
        minWidth: 880, tableLayout: "fixed",
        "& thead th": { backgroundColor: "background.paper", fontWeight: 700, whiteSpace: "nowrap", fontSize: "0.76rem" },
        "& td, & th": { px: 0.75, py: 0, height: 26, verticalAlign: "middle", borderRight: 1, borderColor: "divider" },
        "& td:first-child, & th:first-child": { px: 0 },
        "& td:last-child, & th:last-child": { borderRight: 0 },
      }}>
        <colgroup>
          <col style={{ width: 34 }} />
          <col />
          {[137, "clamp(126px, 13vw, 185px)", 80, 78, 84, 86, 97].map((width, index) => <col key={index} style={{ width }} />)}
        </colgroup>
        <TableHead>
          <TableRow>
            <TableCell padding="none" align="center">
              <Checkbox size="small" sx={checkbox} checked={checked > 0 && checked === candidates.length} indeterminate={checked > 0 && checked < candidates.length}
                disabled={fetching || !candidates.length} inputProps={{ "aria-label": "Select files on this page" }}
                onChange={(_, value) => onSelect(candidates, value)} />
            </TableCell>
            {columns.map(([key, label]) => {
              const sorted = filters.sort === key || key === "status" && filters.sort === "priority";
              return <TableCell key={key} sortDirection={sorted ? filters.descending ? "desc" : "asc" : false}>
                <TableSortLabel active={sorted} direction={filters.descending && sorted ? "desc" : "asc"}
                  onClick={() => onChange({ sort: key, descending: sorted ? !filters.descending : key === "updated", offset: 0 })}>
                  {label}
                </TableSortLabel>
              </TableCell>;
            })}
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map(row => {
            const selectedRow = Boolean(row.path && selected.has(row.path));
            const active = activeId === row.id;
            const updated = new Date(row.updated_at);
            return <TableRow hover key={row.id} selected={selectedRow || active}>
              <TableCell padding="none" align="center">
                <Checkbox size="small" sx={checkbox} checked={selectedRow} disabled={fetching || !canSelect(row)}
                  onChange={(_, value) => onSelect([row], value)} inputProps={{ "aria-label": `Select ${row.target}` }} />
              </TableCell>
              <TableCell component="th" scope="row" sx={{ overflow: "hidden" }}>
                <Stack direction="row" alignItems="center" gap={0.5} minWidth={0}>
                  <Tooltip title={row.location || row.target} describeChild disableInteractive>
                    <Button component={Link} to={buildRunRoute(row.run_id)} size="small" color="secondary"
                      sx={{ display: "block", p: 0, minWidth: 0, fontSize: "0.78rem", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {row.target}
                    </Button>
                  </Tooltip>
                  {row.kind !== "object" && <Typography variant="caption" color="text.secondary">{kinds[row.kind]}</Typography>}
                  <Button size="small" color="secondary" aria-label={`Actions for ${row.target}`} aria-expanded={active}
                    aria-controls={active ? "queue-row-actions" : undefined} disabled={fetching}
                    onClick={event => onActions(row, event.currentTarget)}
                    sx={{ ml: "auto", minWidth: 0, px: 0.5, py: 0, fontSize: "0.72rem", flexShrink: 0 }}>
                    <Box component="span" sx={{ display: { xs: "none", sm: "inline" } }}>Actions</Box>
                    <AccountTreeOutlined sx={{ display: { xs: "block", sm: "none" }, fontSize: 16 }} />
                  </Button>
                </Stack>
              </TableCell>
              <TableCell><Stack direction="row" alignItems="center" gap={0.5}>
                <StatusCell status={row.status} disposition />
                {row.status === "paused" && row.controls.includes("resume") && <Button size="small" color="secondary" disabled={fetching || resuming}
                  aria-label={`Resume run for ${row.target}`} onClick={() => onResume(row)} sx={{ minWidth: 0, py: 0, px: 0.25, fontSize: "0.72rem" }}>
                  Resume
                </Button>}
              </Stack></TableCell>
              <TableCell><Typography variant="caption" component="div" noWrap title={[row.tool, row.tool_id].filter(Boolean).join(" · ")}>{row.tool}</Typography></TableCell>
              {queueStages.map(stage => <TableCell key={stage}><StatusCell {...row.stages[stage]} /></TableCell>)}
              <TableCell><Typography variant="caption" title={updated.toLocaleString()}>
                {Number.isNaN(updated.getTime()) ? "—" : dateFormat.format(updated)}
              </Typography></TableCell>
            </TableRow>;
          })}
          {!rows.length && <TableRow><TableCell colSpan={9} sx={{ height: 44 }} align="center">
            <Typography variant="body2" color="text.secondary">No matching work in the queue.</Typography>
            {filters.offset > 0 && <Button onClick={() => onChange({ offset: 0 })}>First page</Button>}
          </TableCell></TableRow>}
        </TableBody>
      </Table>
    </TableContainer>
    <TablePagination component="div" count={total} page={page} rowsPerPage={filters.limit} rowsPerPageOptions={[25, 50, 100]}
      labelRowsPerPage="Rows" labelDisplayedRows={({ from, to, count }) => `${from}–${to} / ${count}`}
      sx={{ flexShrink: 0, borderTop: 1, borderColor: "divider",
        "& .MuiTablePagination-toolbar": { minHeight: 30, px: 0.5 },
        "& .MuiTablePagination-actions": { ml: 0.5 },
        "& .MuiIconButton-root": { p: 0.5 },
        "& .MuiTablePagination-displayedRows, & .MuiTablePagination-selectLabel": { fontSize: "0.75rem" },
      }}
      onPageChange={(_, next) => onChange({ offset: next * filters.limit })}
      onRowsPerPageChange={event => onChange({ limit: Number(event.target.value), offset: 0 })} />
  </Paper>;
}
