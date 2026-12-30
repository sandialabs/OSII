import { useState, type ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Typography,
} from "@mui/material";
import { type Lineage } from "../../../api/inspection";
import { queueSavedFileEmbeddings } from "../../../api/queue";
import { ProcessingOptions } from "../../../components/discovery/ProcessingOptions";
import { buildRunRoute } from "../../../utils/routes";
import { friendly, missingText, reviewLabel, summaryLabel, textLabel } from "./inspectionLabels";

export function SummaryAction({ ids, label, excerpt }: { ids: string[]; label: string; excerpt: boolean }) {
  return <ProcessingOptions label={label} fileIds={ids} outcome="summary" initialMode={excerpt ? "different" : "missing"}
    buttonLabel={excerpt ? (ids.length > 1 ? "Replace excerpts" : "Replace excerpt")
      : ids.length > 1 ? "Write summaries" : "Write summary"} />;
}

export function IndexSelection({ ids }: { ids: string[] }) {
  const [open, set] = useState(false);
  const client = useQueryClient();
  const job = useMutation({
    mutationFn: () => queueSavedFileEmbeddings(ids),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["processing-runs"] });
      set(false);
    },
  });
  if (!ids.length) return null;
  return job.data ? <Button size="small" component={Link} to={buildRunRoute(job.data.run_id)}>View index run</Button> : <>
    <Button size="small" onClick={() => set(true)}>Index text</Button>
    <Dialog open={open} onClose={job.isPending ? undefined : () => set(false)} maxWidth="xs" aria-labelledby="index-title">
      <DialogTitle id="index-title">Index saved text?</DialogTitle>
      <DialogContent>
        The configured embedding model will receive saved text from {ids.length.toLocaleString()} selected {ids.length === 1 ? "file" : "files"}.
        {job.error && <Alert severity="error">{job.error.message}</Alert>}
      </DialogContent>
      <DialogActions>
        <Button disabled={job.isPending} onClick={() => set(false)}>Cancel</Button>
        <Button disabled={job.isPending} variant="contained" onClick={() => job.mutate()}>Queue indexing</Button>
      </DialogActions>
    </Dialog>
  </>;
}

function Result({ label, children, action }: { label: string; children: ReactNode; action?: ReactNode }) {
  return <Box sx={{
    display: "grid", gridTemplateColumns: { xs: "1fr", sm: "minmax(110px, 22%) 1fr auto" },
    gap: { xs: 0.25, sm: 1 }, alignItems: "center", px: 1.5, py: 0.85, minHeight: 43,
    "& + &": { borderTop: 1, borderColor: "divider" }, overflowWrap: "anywhere",
  }}>
    <Typography variant="body2" fontWeight={700}>{label}</Typography>
    <Box sx={{ typography: "body2" }}>{children}</Box>
    {action && <Box>{action}</Box>}
  </Box>;
}

const note = (text: string) => <Typography display="block" variant="caption" color="text.secondary">{text}</Typography>;

export function DocumentOverview({ data }: { data: Lineage }) {
  const doc = data.document;
  const file = { fileIds: [doc.file_id], label: doc.filename };
  const hasText = !missingText(doc);
  const current = data.products.filter(p => p.is_current);
  const summary = current.find(p => p.product === "summary");
  const flags = doc.flagged.split(", ");
  const metadata = current.find(p => ["metadata", "document_metadata"].includes(p.product));
  const index = data.embeddings.filter(e => !!e.chunks);
  const other = data.text.filter(t => !t.is_primary && t.status === "done" && !!t.text_chars);
  const unavailable = data.embeddings.some(e => !e.readable);
  const review = reviewLabel(doc);
  const indexed = index.length > 0;
  const needsIndex = flags.includes("embeddings") || index.some(e => e.input_id && !["edited", "canonical", doc.primary_id].includes(e.input_id));
  const outdated = (p: typeof summary) => p?.input_state === "different" || !!p?.needs_review;
  const protectedSummary = doc.summary_origin === "human";
  const compare = data.runs.find(r => r.plan_id);
  const indexSources = new Set(index.map(e => data.text.find(t => t.variant_id === e.input_id)));
  const reader = indexSources.size === 1 ? [...indexSources][0] : undefined;
  return <>
    {review && <Alert severity="warning" sx={{ py: 0 }}>{review}</Alert>}
    <Paper component="section" variant="outlined" aria-label="Current results">
      <Result label="Text" action={<ProcessingOptions {...file} outcome="text"
        buttonLabel={hasText ? "Try another reader" : "Choose reader"} />}>
        {textLabel(doc)}{hasText && !doc.edited && doc.text_chars != null && " · " + doc.text_chars.toLocaleString() + " characters"}
        {other.length > 0 && note("Also saved · " + [...new Set(other.map(t => friendly(t.processor)))].join(", ") + " (alternate)")}
        {!!doc.edited && note("Your edited text takes priority.")}
      </Result>
      <Result label="Summary" action={hasText && !protectedSummary && (
        !doc.summary_origin || summaryLabel(doc) === "Excerpt"
          ? <SummaryAction label={doc.filename} ids={file.fileIds} excerpt={!!doc.summary_origin} />
          : <ProcessingOptions {...file} buttonLabel="Try another model" initialMode="different" outcome="summary" />)}>
        {summary?.model_source === "target" && !protectedSummary ? "Requested model · " : ""}{summaryLabel(doc)}
        {doc.summary_origin === "unversioned" && note("No saved revision history.")}
        {protectedSummary && note("Processing keeps your edit.")}
        {(outdated(summary) || flags.includes("syntheses")) && note("Check against current text.")}
      </Result>
      <Result label="Search index" action={hasText && (needsIndex || (!indexed && !unavailable)) &&
        <IndexSelection ids={file.fileIds} />}>
        {indexed ? "Indexed · " + [...new Set(index.map(e => e.model))].join(", ")
          : unavailable ? "Coverage unknown" : !hasText ? "Needs text first" : "Not indexed"}
        {reader && data.text.length > 1 && note("From " + (reader.is_primary ? "primary" : "alternate") + " text · " + (reader.is_primary && !doc.edited ? textLabel(doc) : friendly(reader.processor)))}
        {needsIndex && note("Check the indexed version.")}
        {index.some(e => e.truncated) && note("Some passages were shortened.")}
        {index.some(e => !e.compatible) && note("Check model compatibility.")}
      </Result>
      {(metadata || flags.includes("document_metadata")) &&
        <Result label="Document metadata" action={hasText && metadata?.origin !== "human" &&
          <ProcessingOptions {...file} outcome="document_metadata" initialMode="refresh" buttonLabel="Suggest metadata" />}>
          {metadata ? metadata.origin === "human" ? "Protected edit" : friendly(metadata.processor) : "No tracked revision"}
          {(flags.includes("document_metadata") || outdated(metadata)) && note("Check against current text.")}
        </Result>}
      {current.filter(p => p !== metadata && p !== summary).map(p =>
        <Result key={p.path} label={p.title || friendly(p.product)}
          action={hasText && ["local.stats-keywords", "stats_keywords"].includes(p.processor ?? "")
            && !current.some(row => row.product === "topics") && <ProcessingOptions {...file} outcome="topics" />}>
          {p.origin === "human" ? "Protected edit" : friendly(p.processor)}
          {outdated(p) && note("Check against current text.")}
        </Result>)}
    </Paper>
    {compare?.plan_id && <Box><ProcessingOptions planId={compare.plan_id} fileIds={file.fileIds} />
      <Typography variant="caption" color="text.secondary">Latest batch · {friendly(compare.extractor || compare.synthesizer || compare.enricher)}</Typography>
    </Box>}
  </>;
}
