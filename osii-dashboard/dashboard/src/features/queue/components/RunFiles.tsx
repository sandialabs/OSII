import { usePageWindow } from "../../../hooks/usePageWindow";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Box, Button, Checkbox, FormControlLabel, LinearProgress, Stack,
  Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TableSortLabel, TextField, Typography,
} from "@mui/material";
import { PageJump } from "./PageJump";
import { getRunSources, inspectRun, type InspectionFilter, type RunInspection } from "../../../api/queue";
import { enricherLabels, processingStatus } from "../../../domain/processingRun";

type Props = {
  data: RunInspection;
  filters: InspectionFilter;
  filter: (patch: Partial<InspectionFilter>) => void;
  pending: boolean;
};

export function RunFiles({ data, filters, filter, pending }: Props) {
  const { run, input_product: product } = data;
  const [cursor, setCursor] = useState(0);
  const scoped = run.workflow === "tool";
  const batch = scoped && Boolean(run.batch_progress);
  const sources = useQuery({
    queryKey: ["processing-runs", "detail", run.id, "sources", cursor],
    queryFn: ({ signal }) => getRunSources(run.id, cursor, signal),
    enabled: batch, gcTime: 0, staleTime: Infinity,
  });
  const total = batch ? run.batch_progress!.documents : data.matched;
  const start = batch ? cursor : filters.offset;
  const next = batch ? sources.data?.next_cursor : start + data.limit < total ? start + data.limit : null;
  const go = (offset: number) => {
    window.reset();
    if (batch) setCursor(offset); else filter({ offset });
  };
  const sourceRows = (items: Awaited<ReturnType<typeof getRunSources>>["items"]): RunInspection["rows"] => items.map(item => ({
    label: item.filename || item.file_id, path: item.source_relpath, stages: {},
    status: item.has_text ? "Text available" : "Skipped · no saved text",
    note: [item.representation, item.full_chars != null ? item.full_chars.toLocaleString() + " chars" : ""].filter(Boolean).join(" · "),
  }));
  const window = usePageWindow({
    queryKey: ["processing-runs", "inspection", run.id, filters, batch], start,
    initial: { rows: batch ? sourceRows(sources.data?.items ?? []) : data.rows, next: next ?? null },
    previous: offset => offset > 0 ? Math.max(0, offset - data.limit) : null,
    disabled: pending, refresh: run.status === "running" ? 3000 : false,
    load: async (offset, signal) => {
      if (batch) {
        const result = await getRunSources(run.id, offset, signal);
        return { rows: sourceRows(result.items), next: result.next_cursor };
      }
      const result = await inspectRun(run.id, { ...filters, offset }, signal);
      return { rows: result.rows, next: offset + result.limit < result.matched ? offset + result.limit : null };
    },
  });
  const { rows, offset: shown, next: following } = window.current;
  if (product) return <Box component="section" aria-label="Analysis input">
    <Typography component="h2" variant="subtitle2">Source table · {product.title} · {product.rows.toLocaleString()} rows</Typography>
    <code>{product.filename} · revision {product.revision}</code>
  </Box>;


  const heading = (key: "file" | "status", label: string) => {
    if (!data.sortable) return label;
    const active = filters.sort === key;
    return <TableSortLabel active={active} direction={active && filters.descending ? "desc" : "asc"}
      onClick={() => filter({ offset: 0, sort: key, descending: active && !filters.descending })}>
      {label}
    </TableSortLabel>;
  };
  const names: Record<string, string> = {
    extraction: "Read text", synthesis: "Summarize", enrichment: enricherLabels(run).action, analysis: "Analyze", embedding: "Embed",
  };
  return <Box component="section" aria-labelledby="run-files">
    <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap" sx={{ py: 0.5 }}>
      <Typography id="run-files" component="h2" variant="subtitle2">{scoped ? "Source files" : "Files"}</Typography>
      {!scoped && <>
        <TextField size="small" placeholder="Find a file or path" value={filters.query}
          slotProps={{ htmlInput: { "aria-label": "Find a file or path", maxLength: 240 } }}
          sx={{ "& input": { py: 0.45 }, width: 210 }}
          onChange={event => filter({ query: event.target.value, offset: 0 })} />
        {(data.issue_count > 0 || filters.failed_only) && <FormControlLabel sx={{ ml: 0 }}
          control={<Checkbox size="small" sx={{ p: 0.5 }} checked={filters.failed_only}
            onChange={(_, checked) => filter({ failed_only: checked, offset: 0 })} />}
          label={<Typography variant="caption">Issues only</Typography>} />}
      </>}
      <Box sx={{ ml: "auto", fontVariantNumeric: "tabular-nums" }}>
        {total > 0 && rows.length > 0 && `${(shown + 1).toLocaleString()}–${(shown + rows.length).toLocaleString()} of ${total.toLocaleString()}`}
      </Box>
      {(shown > 0 || following != null) && <>
        {!batch && <PageJump label="Files page" offset={shown} limit={data.limit} total={total} disabled={pending} go={go} />}
        <Button aria-label="Previous files" disabled={pending || shown === 0} onClick={() => go(Math.max(0, shown - data.limit))}>Previous</Button>
        <Button aria-label="Next files" disabled={pending || following == null} onClick={() => following != null && go(following)}>Next</Button>
      </>}
    </Stack>
    {data.source_tree && <Box component="code" sx={{ overflowWrap: "anywhere" }}>{data.source_tree}</Box>}
    {(pending || (batch && sources.isPending)) && <LinearProgress aria-label="Loading run files" />}
    {sources.isError && <Alert severity="warning" action={<Button onClick={() => void sources.refetch()}>Retry</Button>}>
      Could not load the saved file list.
    </Alert>}
    {!rows.length && !pending && !sources.isError && (!batch || !sources.isPending) &&
      <Typography variant="body2" color="text.secondary">{filters.query || filters.failed_only || start > 0 ?
        "No matching files." : "No file list was recorded for this run."}</Typography>}
    {window.warning}
    {rows.length > 0 && <TableContainer {...window.scroll} sx={{ maxHeight: "60vh" }}>
      <Table size="small" stickyHeader aria-label="Files and processors" sx={{
        minWidth: scoped ? 510 : 680, tableLayout: "fixed", "& td, & th": { fontSize: 12, py: 0.55, px: 1, verticalAlign: "top" },
        "& td": { overflowWrap: "anywhere" }, "& th": { bgcolor: "grey.100", backgroundImage: "none", lineHeight: 1.6 },
      }}>
        <TableHead><TableRow>
          <TableCell sx={{ width: scoped ? "50%" : "36%" }} sortDirection={filters.sort === "file" ? (filters.descending ? "desc" : "asc") : false}>{heading("file", "File")}</TableCell>
          <TableCell sx={{ width: scoped ? "24%" : "15%" }} sortDirection={filters.sort === "status" ? (filters.descending ? "desc" : "asc") : false}>{heading("status", "Status")}</TableCell>
          <TableCell>{scoped ? "Input" : "Steps"}</TableCell>
          {!scoped && <TableCell align="right" sx={{ width: 74 }}>Time</TableCell>}
        </TableRow></TableHead>
        <TableBody>{window.pages.flatMap(page => page.rows.map((row, i) => <TableRow hover key={page.offset + i} data-page={page.offset}>
          <TableCell>
            <Box title={row.path || row.label} sx={{ fontWeight: 600 }}>{row.label}</Box>
            {row.path && row.path !== row.label &&
              <Box title={row.path} sx={{ direction: "rtl", textAlign: "left", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", color: "text.secondary" }}>
                <bdi>{row.path}</bdi>
              </Box>}
          </TableCell>
          <TableCell sx={{ color: ["partial", "error"].includes(row.status) ? "error.main" : undefined }}>
            {row.status === "included" ? "Included" : processingStatus(row.status)}
          </TableCell>
          <TableCell>
            {Object.entries(row.stages).map(([name, stage]) => <Box key={name}
              sx={{ color: ["error", "partial"].includes(stage.status) ? "error.main" : undefined }}>
              {names[name] || name} · {processingStatus(stage.status)}
              {stage.processor && !["skipped", "reused"].includes(stage.status) && <code> · {stage.processor}</code>}
            </Box>)}
            {row.note && <Box sx={{ color: "text.secondary" }}>{row.note}</Box>}
            {!Object.keys(row.stages).length && !row.note && "—"}
          </TableCell>
          {!scoped && <TableCell align="right" sx={{ fontVariantNumeric: "tabular-nums" }}>
            {row.seconds == null ? "—" : row.seconds.toFixed(2) + "s"}
          </TableCell>}
        </TableRow>))}</TableBody>
      </Table>
    </TableContainer>}
  </Box>;
}
