import { useState } from "react";
import { Box, Button, Checkbox, Chip, Paper, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography } from "@mui/material";
import { Link } from "react-router-dom";
import { formatFileSize } from "../files/components/FileCard";
import { ReviewScan } from "../queue/components/ScanInventory";
import { buildFileRoute } from "../../utils/routes";
import type { Panel } from "./api";

const format = (bytes: number | null) => formatFileSize(bytes) ?? "—";
const label = { analysis: "Analysis", files: "List files", group: "Group files", passages: "Search text", prepare_queue: "Prepare selection" };

export function Results({ panel, scan, focus }: { panel: Panel; scan?: string; focus?: string }) {
  const { step, rows } = panel;
  const [view, setView] = useState(step.view);
  const [review, setReview] = useState(false);
  const [selected, setSelected] = useState(() => new Set(step.action === "prepare_queue"
    ? rows.flatMap(row => "id" in row ? [row.id] : []) : []));
  const queue = rows.flatMap(row => "id" in row && selected.has(row.id) ? [row] : []);
  const groups = rows.filter(row => "label" in row);
  const size = step.metric === "bytes";
  const max = Math.max(1, ...groups.map(row => size ? row.size ?? 0 : row.n));
  const description = [label[step.action], step.action === "group" ? "by " + (step.group === "year" ? "year modified" : step.group) : "",
    step.query && "“" + step.query + "”", step.suffix, step.action !== "group" && step.order !== "found" && step.order].filter(Boolean).join(" · ");
  return <Stack spacing={1.25}>
    <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
      <Typography variant="caption" sx={{ flex: 1, minWidth: 150, overflowWrap: "anywhere" }} color="text.secondary">
        {description}
      </Typography>
      {step.action === "group" && <>
        <Chip size="small" label={panel.total_files?.toLocaleString() + " files · " + format(panel.total_bytes ?? null)} />
        <Button size="small" color="secondary" onClick={() => setView(view === "table" ? "bars" : "table")}>
          {view === "table" ? "Show chart" : "Show table"}
        </Button>
      </>}
      {queue.length > 0 && <Button size="small" variant="contained" color="secondary" onClick={() => setReview(true)}>
        Review &amp; queue {queue.length}
      </Button>}
    </Stack>
    {panel.partial_coverage && <Typography variant="body2" role="status" color="warning.main">
      {panel.files_with_evidence
        ? `Passages from ${panel.files_with_evidence} selected ${panel.files_with_evidence === 1 ? "file" : "files"}. Other selected files are missing from this result.`
        : "No supporting passages were found in the selected files."}
    </Typography>}
    {review && scan && <ReviewScan id={scan} entries={queue} onClose={() => setReview(false)} />}
    {!rows.length ? <Typography variant="body2" color="text.secondary">No matches in this scope.</Typography>
    : step.action === "passages" ? rows.map(row => "snippet" in row && <Paper key={row.ref} data-evidence={row.ref} variant="outlined"
      sx={{ p: 1.5, bgcolor: focus === row.ref ? "action.selected" : undefined }}>
      <Button component={Link} size="small" color="secondary" to={buildFileRoute({ fileId: row.file_id, page: row.page,
        charStart: row.char_start, charEnd: row.char_end })} sx={{ textAlign: "left" }}>
        [{row.ref}] {row.filename}{row.page ? " · p. " + row.page : ""}
      </Button>
      {row.folder && <Typography variant="caption" component="div" sx={{ overflowWrap: "anywhere", mb: .5 }}
        color="text.secondary">{row.folder}</Typography>}
      <Typography variant="body2" sx={{ overflowWrap: "anywhere", whiteSpace: "pre-wrap" }}>{row.snippet}</Typography>
    </Paper>)
    : groups.length && view === "bars" ? <Stack component="figure" aria-label={step.title} spacing={1} sx={{ mx: 0 }}>
      <Typography component="figcaption" variant="caption" fontWeight={700}>{size ? "Storage" : "File count"} by {step.group === "year" ? "year modified" : step.group}</Typography>
      {groups.map(row => <Box key={row.label} data-evidence={row.ref} sx={{ display: "grid", gridTemplateColumns: "minmax(95px, 32%) 1fr 78px",
        alignItems: "center", gap: 1, bgcolor: focus && focus === row.ref ? "action.selected" : undefined }}>
        <Typography noWrap title={row.label} variant="body2">{row.ref && "[" + row.ref + "] "}{row.label}</Typography>
        <Box sx={{ bgcolor: "action.hover", borderRadius: 0.6, overflow: "hidden" }}>
          <Box sx={{ height: 18, width: (100 * (size ? row.size ?? 0 : row.n) / max) + "%", bgcolor: "secondary.main" }} />
        </Box>
        <Typography variant="body2" textAlign="right" sx={{ fontVariantNumeric: "tabular-nums" }}>
          {size ? format(row.size) : row.n.toLocaleString()}
        </Typography>
      </Box>)}
    </Stack>
    : <TableContainer component={Paper} variant="outlined">
      <Table size="small" aria-label={step.title} sx={{ "& td, & th": { px: 1, py: 0.75, fontSize: "0.8rem" } }}>
        <TableHead><TableRow>
          {groups.length ? <><TableCell>Group</TableCell><TableCell>Files</TableCell><TableCell>Size</TableCell></>
            : <>{scan && <TableCell padding="checkbox" />}<TableCell>File</TableCell><TableCell>Size</TableCell><TableCell>Modified</TableCell></>}
        </TableRow></TableHead>
        <TableBody>{rows.map((row, index) => <TableRow key={index} data-evidence={row.ref} selected={Boolean(focus && row.ref === focus)}>
          {"label" in row ? <><TableCell sx={{ overflowWrap: "anywhere" }}>{row.ref && "[" + row.ref + "] "}{row.label}</TableCell>
            <TableCell>{row.n.toLocaleString()}</TableCell><TableCell>{format(row.size)}</TableCell></>
          : "name" in row && <>
            {"id" in row && <TableCell padding="checkbox"><Checkbox size="small" inputProps={{ "aria-label": "Select " + row.name }}
              checked={selected.has(row.id)} onChange={(_, checked) => {
                const next = new Set(selected);
                if (checked) next.add(row.id); else next.delete(row.id);
                setSelected(next);
              }} sx={{ p: 0 }} /></TableCell>}
            <TableCell sx={{ overflowWrap: "anywhere" }}>
              {row.ref && "[" + row.ref + "] "}
              {"file_id" in row ? <Link to={buildFileRoute({ fileId: row.file_id })}>{row.name}</Link> : row.name}
              {row.folder && <Typography display="block" variant="caption" color="text.secondary">{row.folder}</Typography>}
            </TableCell>
            <TableCell sx={{ whiteSpace: "nowrap" }}>{format(row.bytes)}</TableCell>
            <TableCell>{row.modified_ms == null ? "—" : new Date(row.modified_ms).toLocaleDateString()}</TableCell>
          </>}
        </TableRow>)}</TableBody>
      </Table>
    </TableContainer>}
    {panel.more && <Typography variant="caption" color="text.secondary">Showing the first {rows.length} results. Narrow your question for more detail.</Typography>}
  </Stack>;
}
