import { usePageWindow } from "../../../hooks/usePageWindow";
import { useLayoutEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, Box, Button, Stack, TextField, Typography } from "@mui/material";
import ContentCopyOutlined from "@mui/icons-material/ContentCopyOutlined";
import { inspectRun, getProcessingRun, runLogPage, type RunInspection } from "../../../api/queue";
import { runReport } from "../../../domain/processingRun";
import { flowTestError } from "../../../domain/processingFlowTests";

export function ReportActions({ id }: { id: string }) {
  const [report, setReport] = useState<string>();
  const [message, setMessage] = useState("");
  const request = useMutation({
    mutationFn: async (copy: boolean) => {
      setMessage("");
      const text = JSON.stringify(runReport(await getProcessingRun(id)), null, 2);
      if (!copy) { setReport(text); return; }
      try {
        await navigator.clipboard.writeText(text);
        setMessage("Run report copied.");
      } catch {
        setReport(text);
        setMessage("Clipboard unavailable. Select and copy the report below.");
      }
    },
    retry: false,
  });
  return <>
    <Button aria-expanded={Boolean(report)} disabled={request.isPending}
      onClick={() => report ? setReport(undefined) : request.mutate(false)}>
      {report ? "Hide diagnostics" : "View diagnostics"}
    </Button>
    <Button startIcon={<ContentCopyOutlined />} disabled={request.isPending} onClick={() => request.mutate(true)}>Copy run report</Button>
    {request.isPending && <Typography variant="caption">Loading full report…</Typography>}
    {request.error && <Alert severity="error">{request.error.message}</Alert>}
    {message && <Typography role="status" variant="caption">{message}</Typography>}
    {report && <TextField label="Run report" multiline rows={9} value={report} fullWidth sx={{ mt: 1 }}
      slotProps={{ input: { readOnly: true, sx: { fontFamily: "monospace", fontSize: 12 } } }} />}
  </>;
}

export function RunIssues({ data, offset, go }: { data: RunInspection; offset: number; go: (n: number) => void }) {
  const { run, issues, issue_count: total, issue_limit: limit } = data;
  const failures = usePageWindow({
    queryKey: ["processing-runs", "failures", run.id], start: offset,
    initial: { rows: issues, next: offset + limit < total ? offset + limit : null },
    previous: position => position > 0 ? Math.max(0, position - limit) : null,
    refresh: run.status === "running" ? 3000 : false,
    load: async (position, signal) => {
      const result = await inspectRun(run.id, { offset: 0, issue_offset: position, query: "", failed_only: false }, signal);
      return { rows: result.issues, next: position + limit < result.issue_count ? position + limit : null };
    },
  });
  const current = failures.current.offset;
  const explain = (error: string) => flowTestError({ ok: false, detail: error }, "Copy run report");
  return <Box component="section" aria-labelledby="run-failures"
    sx={{ borderLeft: 3, borderColor: "error.main", pl: 1.25, my: 0.75, overflowWrap: "anywhere" }}>
    <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
      <Typography id="run-failures" component="h2" variant="subtitle2" color="error">Failures</Typography>
      {total > 0 && <span>{total > limit ? `${current + 1}–${current + failures.current.rows.length} of ` : ""}{total.toLocaleString()}</span>}
      {(offset > 0 || total > limit) && <>
        <Button disabled={!current} onClick={() => { failures.reset(); go(Math.max(0, current - limit)); }}>Previous failures</Button>
        <Button disabled={current + limit >= total} onClick={() => { failures.reset(); go(current + limit); }}>Next failures</Button>
      </>}
    </Stack>
    {data.messages.map((message, index) => <Box key={message} sx={{ whiteSpace: "pre-wrap" }}>
      {!index && run.error_phase && <strong>{run.error_phase} · </strong>}{explain(message)}
    </Box>)}
    {failures.warning}
    <Box {...failures.scroll} sx={{ maxHeight: "40vh", overflow: "auto" }}>
    {failures.pages.flatMap(page => page.rows.map((item, i) => <Box data-page={page.offset} key={page.offset + i} sx={{ py: 0.35 }}>
      <b title={item.path}>{item.label}</b>
      {item.problems.map(({ processor, error }, j) =>
        <Box key={j} sx={{ fontFamily: "monospace", whiteSpace: "pre-wrap" }}>{processor && <strong>{processor} · </strong>}{explain(error)}</Box>)}
    </Box>))}
    </Box>
    {!data.messages.length && total === 0 && <span>Check the run log for details.</span>}
  </Box>;
}

function LogLines({ id, count }: { id: string; count: number }) {
  const [before, setBefore] = useState<number | null>(null);
  const log = useQuery({
    queryKey: ["processing-runs", "log", id, before, before == null ? count : null],
    queryFn: ({ signal }) => runLogPage(id, before, signal), gcTime: 0,
  });
  const page = log.data;
  const lines = usePageWindow({
    queryKey: ["processing-runs", "log-lines", id], start: page?.start ?? 0,
    initial: { rows: page?.logs ?? [], next: page && page.end < count ? page.end : null },
    previous: offset => offset > 0 ? Math.max(0, offset - 100) : null,
    load: async (offset, signal) => {
      // Align the earliest partial block to the end of the run.
      const end = offset === 0 ? count % 100 || 100 : offset + 100;
      const result = await runLogPage(id, Math.min(end, count), signal);
      return { rows: result.logs.slice(offset - result.start), next: result.end < count ? result.end : null };
    },
  });
  useLayoutEffect(() => {
    const el = lines.scroll.ref.current;
    if (el && page && before === null) el.scrollTop = el.scrollHeight;
  }, [page?.start, before]);
  const first = lines.current.offset;
  const end = first + lines.current.rows.length;
  return <>
    <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
      <Button disabled={log.isFetching} onClick={() => void log.refetch()}>Refresh log</Button>
      {page && page.total > 0 && <>
        <span>Lines {first + 1}–{end} of {page.total}</span>
        {page.total > 100 && <>
          <Button disabled={!first} onClick={() => { lines.reset(); setBefore(first); }}>Older</Button>
          <Button disabled={end >= count} onClick={() => { lines.reset(); setBefore(end + 100 >= count ? null : end + 100); }}>Newer</Button>
          {end < count && <Button onClick={() => { lines.reset(); setBefore(null); const el = lines.scroll.ref.current; if (el) el.scrollTop = el.scrollHeight; }}>Latest</Button>}
        </>}
      </>}
    </Stack>
    {log.error && <Alert severity="error">{log.error.message}</Alert>}
    {lines.warning}
    {page && <Box {...lines.scroll} sx={{ maxHeight: "35vh", overflow: "auto", whiteSpace: "pre-wrap", overflowWrap: "anywhere",
      fontFamily: "monospace", fontSize: 12, lineHeight: 1.5, bgcolor: "#18222c", color: "#edf3f8", p: 1, m: 0 }}>
      {page.logs.length ? lines.pages.map(chunk => <div key={chunk.offset} data-page={chunk.offset}>{chunk.rows.join("\n")}</div>) : "No log entries yet."}
    </Box>}
  </>;
}

export function RunLog({ id, count }: { id: string; count: number }) {
  const [open, setOpen] = useState(false);
  return <Box component="details" onToggle={event => setOpen(event.currentTarget.open)}
    sx={{ borderTop: 1, borderBottom: 1, borderColor: "divider", my: 0.5, py: 0.5 }}>
    <Box component="summary" sx={{ cursor: "pointer", fontWeight: 600 }}>
      <span>Run log</span> <Box component="span" sx={{ color: "text.secondary", fontWeight: 400 }}>({count.toLocaleString()})</Box>
    </Box>
    {open && <LogLines id={id} count={count} />}
  </Box>;
}
