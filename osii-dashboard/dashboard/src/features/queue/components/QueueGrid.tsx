import {
  Box, Button, Checkbox, Chip, IconButton, Paper, Stack, Table, TableBody, TableCell, TableContainer,
  TableHead, TablePagination, TableRow, TableSortLabel, Tooltip, Typography,
} from "@mui/material";
import MoreHoriz from "@mui/icons-material/MoreHoriz";
import { Link } from "react-router-dom";
import { queueStages, type QueueFilters, type QueueRow } from "../../../api/queue";
import { processingStatus } from "../../../domain/processingRun";
import { buildRunRoute } from "../../../utils/routes";

const titles = { extraction: "Extraction", synthesis: "Synthesis", enrichment: "Enrichment", embedding: "Embeddings" };
const kinds = { object: "File", folder: "Folder", collection: "Collection", root: "Library" };
const columns = [
  ["target", "File or scope"], ["tool", "Process"], ["status", "Disposition"],
  ...queueStages.map(stage => [stage, titles[stage]] as const), ["updated", "Updated"],
] as const;
const dateFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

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
    sx={{ height: 20, fontSize: "0.72rem", "& .MuiChip-label": { px: 0.75 } }} /></Tooltip>;
}

export function QueueGrid({ rows, total, filters, fetching, selected, canSelect, onSelect, onMenu, onChange }: {
  rows: QueueRow[];
  total: number;
  filters: QueueFilters;
  fetching: boolean;
  selected: ReadonlyMap<string, string>;
  canSelect: (row: QueueRow) => boolean;
  onSelect: (rows: QueueRow[], checked: boolean) => void;
  onMenu: (row: QueueRow, anchor: HTMLElement) => void;
  onChange: (change: Partial<QueueFilters>) => void;
}) {
  const candidates = rows.filter(canSelect);
  const checked = candidates.filter(row => row.path && selected.has(row.path)).length;
  const page = Math.min(Math.floor(filters.offset / filters.limit), Math.max(0, Math.ceil(total / filters.limit) - 1));
  return <Paper variant="outlined" sx={{ overflow: "hidden" }}>
    <TableContainer sx={{ maxHeight: "calc(100dvh - 260px)", minHeight: 160 }} aria-busy={fetching}>
      <Table size="small" stickyHeader aria-label="Processing queue" sx={{
        minWidth: 1020, tableLayout: "fixed",
        "& th": { bgcolor: "action.hover", backgroundColor: "background.paper", fontWeight: 700, whiteSpace: "nowrap" },
        "& td, & th": { px: 1, py: 0.25, borderRight: 1, borderColor: "divider" },
        "& td:last-child, & th:last-child": { borderRight: 0 },
      }}>
        <TableHead>
          <TableRow>
            <TableCell padding="checkbox" sx={{ width: 36 }}>
              <Checkbox size="small" checked={checked > 0 && checked === candidates.length} indeterminate={checked > 0 && checked < candidates.length}
                disabled={fetching || !candidates.length} inputProps={{ "aria-label": "Select files on this page" }}
                onChange={(_, value) => onSelect(candidates, value)} />
            </TableCell>
            {columns.map(([key, label], column) => {
              const sorted = filters.sort === key || key === "status" && filters.sort === "priority";
              return <TableCell key={key} sortDirection={sorted ? filters.descending ? "desc" : "asc" : false}
                sx={{ width: [214, 156, 152, 90, 86, 92, 90, 106][column] }}>
                <TableSortLabel active={sorted} direction={filters.descending && sorted ? "desc" : "asc"}
                  onClick={() => onChange({ sort: key, descending: sorted ? !filters.descending : key === "updated", offset: 0 })}>
                  {label}
                </TableSortLabel>
              </TableCell>;
            })}
            <TableCell sx={{ width: 40 }} aria-label="Actions" />
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map(row => {
            const selectedRow = Boolean(row.path && selected.has(row.path));
            const updated = new Date(row.updated_at);
            return <TableRow hover key={row.id} selected={selectedRow}>
              <TableCell padding="checkbox">
                <Checkbox size="small" checked={selectedRow} disabled={fetching || !canSelect(row)}
                  onChange={(_, value) => onSelect([row], value)} inputProps={{ "aria-label": `Select ${row.target}` }} />
              </TableCell>
              <TableCell component="th" scope="row" sx={{ overflow: "hidden" }}>
                <Stack direction="row" alignItems="center" gap={0.75}>
                  <Tooltip title={row.location || row.target} describeChild disableInteractive>
                    <Button component={Link} to={buildRunRoute(row.run_id)} size="small"
                      sx={{ display: "block", p: 0, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {row.target}
                    </Button>
                  </Tooltip>
                  {row.kind !== "object" && <Typography variant="caption" color="text.secondary">{kinds[row.kind]}</Typography>}
                </Stack>
              </TableCell>
              <TableCell><Typography variant="body2" noWrap title={row.tool_id || row.tool}>{row.tool}</Typography></TableCell>
              <TableCell><StatusCell status={row.status} disposition /></TableCell>
              {queueStages.map(stage => <TableCell key={stage}><StatusCell {...row.stages[stage]} /></TableCell>)}
              <TableCell><Typography variant="caption" title={updated.toLocaleString()}>
                {Number.isNaN(updated.getTime()) ? "—" : dateFormat.format(updated)}
              </Typography></TableCell>
              <TableCell align="center"><IconButton size="small" aria-label={`Actions for ${row.target}`} disabled={fetching}
                onClick={event => onMenu(row, event.currentTarget)}><MoreHoriz fontSize="small" /></IconButton></TableCell>
            </TableRow>;
          })}
          {!rows.length && <TableRow><TableCell colSpan={10} sx={{ height: 96 }} align="center">
            <Typography variant="body2" color="text.secondary">No matching work in the queue.</Typography>
            {filters.offset > 0 && <Button onClick={() => onChange({ offset: 0 })}>First page</Button>}
          </TableCell></TableRow>}
        </TableBody>
      </Table>
    </TableContainer>
    <TablePagination component="div" count={total} page={page} rowsPerPage={filters.limit} rowsPerPageOptions={[25, 50, 100]}
      onPageChange={(_, next) => onChange({ offset: next * filters.limit })}
      onRowsPerPageChange={event => onChange({ limit: Number(event.target.value), offset: 0 })} />
  </Paper>;
}
