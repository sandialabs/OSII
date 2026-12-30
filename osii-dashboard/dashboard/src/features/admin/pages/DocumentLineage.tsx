import { Fragment, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  Alert, Box, Button, Chip, IconButton, LinearProgress, Paper, Stack, Table, TableBody,
  TableCell, TableContainer, TableHead, TableRow, Typography,
} from "@mui/material";
import { KeyboardArrowDown, KeyboardArrowRight } from "@mui/icons-material";
import { lineage, type Lineage } from "../../../api/inspection";
import { libraryId } from "../../../api/librarySession";
import { ProcessingOptions } from "../../../components/discovery/ProcessingOptions";
import { buildFileRoute, buildRunRoute } from "../../../utils/routes";
import { DocumentOverview } from "./DocumentOverview";
import { recordLink } from "../recordLinks";

const date = (value: string | null) => value ? new Date(value).toLocaleString() : "Unknown";
const short = (id: string) => id.slice(0, 8);
const detail = (label: string) => <Typography variant="caption" color="text.secondary" display="block">{label}</Typography>;
function runLink(id: string | null, linked: number) {
  return id && linked ? <Link title={id} to={buildRunRoute(id)}>Run {short(id)}</Link> : id ? "Run unavailable" : "Unknown";
}
function source(row: Lineage["text"][number] | Lineage["products"][number]) {
  const name = [row.processor, row.version].filter(Boolean).join(" ") || "Unknown";
  return <>{("origin" in row && row.origin === "human" ? "Based on " : "") + name}{row.model && detail(("model_source" in row && row.model_source === "target" ? "Target · " : "") + row.model)}</>;
}
function section(name: string, columns: string[], rows: ReactNode[], empty: string) {
  return <Box component="section">
    <Typography variant="subtitle1" component="h3" fontWeight={750} sx={{ mb: 0.5 }}>{name} · {rows.length}</Typography>
    {rows.length ? <TableContainer component={Paper} variant="outlined" sx={{ maxHeight: "48vh" }}>
      <Table stickyHeader size="small" aria-label={name} sx={{
        "& th, & td": { py: 0.5, px: 1, fontSize: 13, overflowWrap: "anywhere" },
        "& th": { whiteSpace: "nowrap", fontWeight: 650 },
        "& td": { minWidth: 82 }, "& td:first-of-type, & th:first-of-type": { minWidth: 30, width: 30, px: 0 },
      }}>
        <TableHead><TableRow><TableCell />{columns.map(label => <TableCell key={label}>{label}</TableCell>)}</TableRow></TableHead>
        <TableBody>{rows}</TableBody>
      </Table>
    </TableContainer> : detail(empty)}
  </Box>;
}

function Evidence({ item, cells, label }: { item: object; cells: ReactNode[]; label: string }) {
  const [open, toggle] = useState(false);
  return <Fragment>
    <TableRow hover>
      <TableCell><IconButton size="small" aria-label={"Inspect " + label} aria-expanded={open} onClick={() => toggle(!open)}>
        {open ? <KeyboardArrowDown fontSize="small" /> : <KeyboardArrowRight fontSize="small" />}
      </IconButton></TableCell>
      {cells.map((cell, i) => <TableCell key={i}>{cell}</TableCell>)}
    </TableRow>
    {open && <TableRow><TableCell colSpan={cells.length + 1}>
      <Box component="pre" sx={{ p: 1, m: 0, fontSize: 12, whiteSpace: "pre-wrap", bgcolor: "action.hover", userSelect: "all" }}>
        {JSON.stringify(item, null, 2)}
      </Box>
    </TableCell></TableRow>}
  </Fragment>;
}

const inputLabels: Record<string, string> = {
  matched: "Text hash matches", version: "Same version", different: "Different input", unknown: "Unverified",
};
export function DocumentLineage({ file, controls, generation }: { file: string; controls: ReactNode; generation: number }) {
  const [history, toggle] = useState(false);
  const query = useQuery({
    queryKey: ["lineage", libraryId(), file, generation], queryFn: ({ signal }) => lineage(file, signal),
    gcTime: 0, retry: false, refetchOnWindowFocus: false,
  });
  const data = query.data;
  const doc = data?.document;
  if (!data || !doc) return <Box>{controls}{query.error ? <Alert severity="error">{query.error.message}</Alert> : <LinearProgress />}</Box>;
  const raw = (table: string, label: string) =>
    <Button size="small" component={Link} to={recordLink(table, table === "documents" ? { file_id: file } :
      { scope_type: "object", scope_id: file })}>{label}</Button>;
  const textSource = (id: string | null) => {
    if (!id) return "Unknown";
    const row = data.text.find(t => t.variant_id === id);
    return row ? (row.is_primary ? "Primary" : "Alternate") + " · " + short(id) : short(id);
  };
  return <Stack spacing={1.5} key={file}>
    <Box>
      <Stack direction="row" alignItems="center" gap={0.5} flexWrap="wrap">
        {controls}
        <Typography component="h2" variant="h6" fontWeight={750} sx={{ flex: "1 1 200px", overflowWrap: "anywhere" }}>
          {doc.filename}
        </Typography>
        <Button component={Link} size="small" to={buildFileRoute({ fileId: file })}>Open file</Button>
        <ProcessingOptions fileIds={[file]} label={doc.filename} />
      </Stack>
      <Typography variant="caption" color="text.secondary" sx={{ overflowWrap: "anywhere" }}>
        {doc.source_relpath}
      </Typography>
    </Box>
    {data.warnings.map(w => <Alert key={w} severity="warning">{w}</Alert>)}
    <DocumentOverview data={data} />
    <Stack direction="row" alignItems="center" flexWrap="wrap" gap={0.75}>
      <Button size="small" aria-expanded={history} onClick={() => toggle(!history)}
        startIcon={history ? <KeyboardArrowDown /> : <KeyboardArrowRight />}>Processing history &amp; technical details</Button>
      {history && <>{raw("documents", "Record")}{raw("artifacts", "Artifacts")}{raw("product_history", "History records")}</>}
      <Typography variant="caption" color="text.secondary">Updated {date(data.as_of)}</Typography>
    </Stack>
    {history && <>
    {doc.summary_origin === "unversioned" && <Alert severity="info">A saved summary has no active revision record.</Alert>}
    {doc.edited === 1 && <Alert severity="info">Edited text takes precedence over the primary extraction. Input hashes are unverified.</Alert>}
    {section("Text versions", ["Role", "Extractor", "Characters", "Created", "Source run"], data.text.map(t =>
      <Evidence key={t.variant_id} label={"text " + t.variant_id} item={t} cells={[
        <>{t.is_primary ? <Chip size="small" color="success" variant="outlined" label="Primary" /> : "Alternate"} {short(t.variant_id)}</>,
        source(t), <>{t.text_chars?.toLocaleString() ?? "Unknown"}{t.status !== "done" && detail(t.status)}</>,
        date(t.created_at), runLink(t.run_id, t.linked),
      ]} />), "No saved text versions.")}
    {section("Product revisions", ["Product", "Revision", "Processor / model", "Input text", "Saved", "Source run"],
      data.products.map(p => <Evidence key={p.path + p.revision_id} item={p} label={p.product + " " + p.revision_id} cells={[
        <Box title={p.path} fontWeight={p.is_current ? 700 : 400}>{p.product.replace(/_/g, " ")}{p.title && p.title.toLowerCase() !== p.product && detail(p.title)}</Box>,
        <>{p.is_current ? <Chip size="small" color="success" variant="outlined" label="Current" /> : p.active ? "Other version" : "Archived"}
          {detail(p.origin === "human" ? "Protected edit" : p.origin || "Unknown origin")}</>,
        source(p), <Box color={p.input_state === "different" ? "warning.main" : undefined}>
          {textSource(p.input_id)}{detail(inputLabels[p.input_state])}</Box>,
        date(p.created_at), <>{runLink(p.run_id, p.linked)}{p.origin === "human" && p.run_id && detail("Inherited")}</>,
      ]} />), "No product revisions recorded.")}
    {doc.unlinked > 0 && detail("Unknown means the saved product has no verified run link. Expand a row for IDs, hashes and parent revisions.")}
    {section("Search indexes", ["Model", "Provider", "Mapped chunks", "Input text", "Compatibility"],
      data.embeddings.map((e, i) => <Evidence key={i} label={"index " + e.model} item={e} cells={[
        e.model, e.provider,
        !e.readable ? "Unavailable" : <>{(e.chunks ?? 0).toLocaleString()}{!!e.truncated && detail(e.truncated + " truncated")}</>,
        e.chunks ? <>{textSource(e.input_id)}{e.representation && detail(e.representation)}</> : "—",
        e.compatible ? "Compatible" : "Incompatible",
      ]} />), "No saved search indexes.")}
    {section("File outcomes", ["Run", "Status", "Processors", "Stages", "Started", "Trial"],
      data.runs.map((r, i) => <Evidence key={i} label={"run " + r.run_id} item={r} cells={[
        <>{runLink(r.run_id, 1)}{detail(r.workflow)}</>,
        <Box color={r.embedding_status === "error" || ["error", "failed", "partial"].includes(r.status) ? "warning.main" : undefined}>
          {r.embedding_status === "error" ? "Embedding failed" : r.status}</Box>,
        <>{[r.extractor, r.synthesizer, r.enricher].filter(Boolean).join(" · ") || "Unknown"}{r.model && detail("Targets · " + r.model)}</>,
        Object.entries({ ...JSON.parse(r.steps), ...(r.embedding_status ? { embedding: r.embedding_status } : {}) }).map(([k, v]) => k + " " + v).join(" · ") || "—",
        date(r.started_at), r.plan_id ? <ProcessingOptions planId={r.plan_id} fileIds={[file]} /> : "—",
      ]} />), "No saved outcomes linked directly to this file.")}
    </>}
  </Stack>;
}
