import { usePageWindow } from "../../hooks/usePageWindow";
import { useState } from "react";
import { Alert, Box, Button, Chip, LinearProgress, Pagination, Stack, TextField, Typography } from "@mui/material";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { controlProcessingRun } from "../../api/queue";
import { buildFileRoute } from "../../utils/routes";
import { Issue } from "./RunStatus";
import { getAnalysis, downloadCoverage, type AnalysisData, type Citation, type Review, type ReviewFilter, type Scope } from "./api";

const outcomes = {
  found: "With findings", none: "No findings", pending: "Remaining", failed: "Failed", missing: "Missing text",
};

function Evidence({ item, filename, id }: { item: Citation; filename: string; id: string }) {
  return <Box sx={{ pl: 1, borderLeft: 2, borderColor: "secondary.main", overflowWrap: "anywhere" }}>
    <Typography variant="body2" fontWeight={600}>{item.observation}</Typography>
    <Typography variant="body2" my={0.4}>“{item.quote}”</Typography>
    <Typography variant="caption">
      <Link to={buildFileRoute({ fileId: id, page: item.page, charStart: item.char_start, charEnd: item.char_end })}>
        [{item.ref}] {filename}{item.page && " · p. " + item.page}
      </Link> · Characters {item.char_start.toLocaleString()}–{item.char_end.toLocaleString()}
    </Typography>
  </Box>;
}

function Answer({ review }: { review: Review }) {
  const [ref, setRef] = useState("");
  const source = review.citations.find(c => c.ref === ref);
  return <Stack gap={1} sx={{ p: 1.5, borderRadius: 1, bgcolor: "action.hover" }}>
    <Typography variant="body2" component="div" sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
      {review.answer?.split(/(\[S\d+\])/g).map((part, i) => {
        const key = part.slice(1, -1);
        const item = review.citations.find(c => c.ref === key);
        return !item || part !== "[" + key + "]" ? part : <Button key={i} size="small" color="secondary"
          aria-pressed={ref === key} title={item.filename} sx={{ px: 0.3, py: 0, minWidth: 0, fontWeight: 700 }}
          onClick={() => setRef(ref === key ? "" : key)}>{part}</Button>;
      })}
    </Typography>
    {source && <Evidence item={source} filename={source.filename} id={source.file_id} />}
  </Stack>;
}

function ResumeControl({ data, refresh }: { data: AnalysisData; refresh: () => void }) {
  const client = useQueryClient();
  const control = useMutation({
    mutationFn: (action: "pause" | "resume" | "retry") => controlProcessingRun(data.run_id, action),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["processing-runs"] });
      refresh();
    }, retry: false,
  });
  const action = data.status === "paused" ? "resume" : data.status === "error" ? "retry"
    : ["queued", "running"].includes(data.status) ? "pause" : undefined;
  if (!action) return null;
  return <>
    <Button color="secondary" size="small" variant="outlined" disabled={control.isPending}
      onClick={() => control.mutate(action)}>
      {action === "pause" ? "Pause" : action === "resume" ? "Resume" : "Retry from checkpoint"}
    </Button>
    {control.error && <Issue title="Could not change run" error={control.error} check={refresh} />}
  </>;
}

export function Coverage({ data, review, filter, change, refresh, scope }: {
  scope: Scope;
  data: AnalysisData; review: Review; filter: ReviewFilter; change: (f: ReviewFilter) => void; refresh: () => void;
}) {
  const download = useMutation({ mutationFn: () => downloadCoverage(data.run_id, scope), retry: false });
  const total = data.coverage.documents;
  const complete = review.examined === total;
  const files = usePageWindow({
    queryKey: ["document-qa", "coverage", data.run_id, scope, filter], start: filter.offset,
    initial: { rows: review.documents, next: review.documents.length === review.limit && filter.offset + review.limit < review.matched ? filter.offset + review.limit : null },
    previous: offset => offset > 0 ? Math.max(0, offset - review.limit) : null,
    refresh: data.status === "running" ? 4000 : false,
    load: async (offset, signal) => {
      const result = (await getAnalysis(data.run_id, scope, signal, { ...filter, offset })).review;
      if (!result) throw Error("Coverage unavailable");
      return { rows: result.documents, next: result.documents.length === result.limit && offset + result.limit < result.matched ? offset + result.limit : null };
    },
  });
  const pages = Math.ceil(review.matched / review.limit);
  return <Stack spacing={1.25}>
    <Box>
      <Stack direction="row" gap={1} flexWrap="wrap" alignItems="center" mb={0.5}>
        <Typography fontWeight={750} color={complete ? "success.main" : "text.primary"}>
          {review.examined.toLocaleString()} of {total.toLocaleString()} files examined
        </Typography>
        <Typography variant="caption" color="text.secondary" sx={{ mr: "auto" }}>
          {data.coverage.processed_characters.toLocaleString()} characters · {review.model}
        </Typography>
        <ResumeControl data={data} refresh={refresh} />
      </Stack>
      <LinearProgress aria-label="Files examined" variant="determinate" color={complete ? "success" : "secondary"}
        value={100 * review.examined / total} sx={{ height: 6, borderRadius: 4 }} />
    </Box>
    {review.missing > 0 && <Alert severity="warning">Incomplete coverage · {review.missing} missing text.
      Read those files in Intake &amp; Setup and start a new analysis to include them.</Alert>}
    {review.answer && <Answer review={review} />}
    <Stack gap={0.75} direction="row" flexWrap="wrap" alignItems="center">
      <Typography fontWeight={700} variant="subtitle2" sx={{ mr: "auto" }}>File coverage</Typography>
      {data.status === "done" && <Button size="small" color="secondary" disabled={download.isPending}
        onClick={() => download.mutate()}>Download coverage CSV</Button>}
      <TextField size="small" placeholder="Find a file" value={filter.query} sx={{ width: 196 }}
        inputProps={{ "aria-label": "Find a file in this analysis", maxLength: 240 }}
        onChange={e => change({ ...filter, query: e.target.value, offset: 0 })} />
    </Stack>
    {download.error && <Issue title="Could not download coverage" error={download.error} />}
    <Stack direction="row" gap={0.65} flexWrap="wrap" aria-label="Filter files by outcome">
      {(["", "found", "none", "pending", "failed", "missing"] as const).map(key => {
        const selected = key === filter.outcome;
        return <Chip key={key} size="small" variant={selected ? "filled" : "outlined"}
          aria-pressed={selected} color={selected ? "secondary" : "default"}
          label={key ? outcomes[key] + " · " + review[key].toLocaleString() : "All · " + total.toLocaleString()}
          onClick={() => change({ ...filter, outcome: key, offset: 0 })} />;
      })}
    </Stack>
    {files.warning}
    <Box {...files.scroll} sx={{ maxHeight: "55vh", overflow: "auto" }}>
      {files.pages.flatMap(chunk => chunk.rows.map(d => <Box data-page={chunk.offset} key={d.file_id} sx={{ py: 0.8, borderBottom: 1, borderColor: "divider" }}>
        <Stack direction="row" gap={0.75} flexWrap="wrap" alignItems="baseline">
          <Typography variant="body2" sx={{ flex: "1 1 180px", overflowWrap: "anywhere" }}>
            <Link to={buildFileRoute({ fileId: d.file_id })}>{d.filename}</Link>
          </Typography>
          {d.sections > 0 && <Typography variant="caption" color="text.secondary">
            {d.completed}/{d.sections} {d.sections === 1 ? "section" : "sections"} · {d.checked.toLocaleString()}/{d.full_chars.toLocaleString()} characters
          </Typography>}
          {!d.findings.length && <Typography variant="caption" fontWeight={650}
            color={d.outcome === "failed" || d.outcome === "missing" ? "warning.dark" : "text.secondary"}>
            {outcomes[d.outcome]}
          </Typography>}
        </Stack>
        {d.findings.length > 0 && <Box component="details"
          sx={{ mt: 0.5, "& summary": { cursor: "pointer", fontWeight: 650, fontSize: 13, color: "secondary.main" } }}>
          <summary>{d.outcome !== "found" && outcomes[d.outcome] + " · "}{d.findings.length} {d.findings.length === 1 ? "finding" : "findings"}</summary>
          <Stack gap={1.25} mt={1}>{d.findings.map(item =>
            <Evidence key={item.ref} item={item} filename={d.filename} id={d.file_id} />)}</Stack>
        </Box>}
      </Box>))}
      {!review.documents.length && <Typography variant="body2">No matching files on this page.</Typography>}
    </Box>
    {(pages > 1 || filter.offset > 0) && <Pagination count={Math.max(1, pages)} size="small" color="secondary"
      page={1 + files.current.offset / review.limit} onChange={(_, page) => { files.reset(); change({ ...filter, offset: (page - 1) * review.limit }); }} />}
    <Typography variant="caption" color="text.secondary">Examined means every section of saved text was reviewed.
      OCR and model errors can hide evidence. A missing match cannot establish absence.</Typography>
  </Stack>;
}
