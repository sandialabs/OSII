import { useState } from "react";
import {
  Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Divider, LinearProgress,
  Link as MuiLink, MenuItem, Paper, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TextField, Typography,
} from "@mui/material";
import ArticleOutlined from "@mui/icons-material/ArticleOutlined";
import CheckOutlined from "@mui/icons-material/CheckOutlined";
import FilterAltOutlined from "@mui/icons-material/FilterAltOutlined";
import RestartAltOutlined from "@mui/icons-material/RestartAltOutlined";
import TableChartOutlined from "@mui/icons-material/TableChartOutlined";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import { ScopePicker } from "../../components/discovery/ScopePicker";
import {
  activeStatus, cancelRun, errorMessage, evidenceHref, keepRun, loadRun, loadTables, prepareTool, runTool, toolLabels,
  type Card, type Catalog, type Result, type Review,
} from "./dashboard";
import { ToolSettings } from "./ToolSettings";

const icons = { extract: TableChartOutlined, filter: FilterAltOutlined, summarize: ArticleOutlined };

function ResultView({ result }: { result: Result }) {
  if (result.artifact_type === "wiki_markdown") return <Box sx={{
    color: "text.primary", fontSize: "0.9rem", "& ul": { pl: 2.5 }, "& li": { mb: 0.75 },
  }}>
    <ReactMarkdown skipHtml components={{
      a: ({ href, children }) => href?.startsWith("/files/")
        ? <MuiLink component={Link} to={href}>{children}</MuiLink> : <>{children}</>,
      img: () => null,
    }}>{result.markdown}</ReactMarkdown>
  </Box>;

  return result.rows.length ? <TableContainer sx={{ maxHeight: 420, border: 1, borderColor: "divider", borderRadius: 1 }}>
    <Table size="small" stickyHeader aria-label={result.title}>
      <TableHead><TableRow>{result.columns.map(column => <TableCell key={column.key} scope="col"
        sx={{ fontWeight: 700, minWidth: 105 }}>{column.label}</TableCell>)}</TableRow></TableHead>
      <TableBody>{result.rows.map((row, index) => <TableRow key={String(row._file ?? index)}>
        {result.columns.map(column => {
          const value = row[column.key];
          const source = row._evidence?.[column.key];
          const text = typeof value === "boolean" ? (value ? "Yes" : "No")
            : typeof value === "string" || typeof value === "number" ? String(value) : "—";
          return <TableCell key={column.key} sx={{ verticalAlign: "top", overflowWrap: "anywhere" }}>
            {source ? <MuiLink component={Link} to={evidenceHref(source)} title="Inspect source evidence">{text}</MuiLink> : text}
          </TableCell>;
        })}
      </TableRow>)}</TableBody>
    </Table>
  </TableContainer> : <Alert severity="info">No rows matched.</Alert>;
}

export function ToolCard({ card, catalog, source, waitingFor, onChange, onRemove, onFollowUp }: {
  card: Card;
  catalog: Catalog;
  source: string;
  waitingFor?: string;
  onChange: (card: Card) => void;
  onRemove: () => void;
  onFollowUp: (kind: "filter" | "summarize", filename: string) => void;
}) {
  const client = useQueryClient();
  const [editing, setEditing] = useState(!card.kept);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [review, setReview] = useState<Review>();
  const [lastReview, setLastReview] = useState<Review>();
  const runId = card.attempt?.runId;
  const run = useQuery({
    queryKey: ["dashboard-run", runId], enabled: Boolean(runId),
    queryFn: ({ signal }) => loadRun(runId!, signal),
    refetchInterval: query => !query.state.data || activeStatus(query.state.data.status) ? 1000 : false,
    retry: 1,
  });
  const isActive = Boolean(runId && (!run.data || activeStatus(run.data.status)) && !run.isError);
  const isExtraction = card.tool.kind === "extract";
  const tables = useQuery({
    queryKey: ["dashboard-tables", card.collection],
    enabled: !isExtraction && Boolean(card.collection),
    queryFn: ({ signal }) => loadTables(card.collection, signal),
  });
  const keptCurrent = runId != null && runId === card.kept?.run_id;
  const effectiveModel = card.model || (catalog.models.some(model => model.alias === catalog.default) ? catalog.default : "") || "";
  const request = (sample: boolean) => ({
    collection_id: card.collection, tool: card.tool, model: card.tool.kind === "filter" ? null : effectiveModel,
    source_table: isExtraction ? null : source, sample,
  });
  const eligible = Boolean(card.collection && (isExtraction || source) && (card.tool.kind === "filter" || effectiveModel));
  const Icon = icons[card.tool.kind];

  function change(patch: Partial<Card>) {
    setError("");
    setReview(undefined);
    setLastReview(undefined);
    onChange({ ...card, ...patch, attempt: undefined });
  }

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await action(); }
    catch (problem) { setError(errorMessage(problem)); }
    finally { setBusy(false); }
  }

  function start(sample: boolean) {
    void perform(async () => {
      const prepared = await prepareTool(request(sample));
      setReview(prepared);
    });
  }

  function confirmRun() {
    if (!review) return;
    const prepared = review;
    setReview(undefined);
    void perform(async () => {
      const response = await runTool(request(prepared.sample), prepared, Boolean(prepared.connection?.remote));
      setLastReview(prepared);
      onChange({ ...card, attempt: { runId: response.run_id, sample: prepared.sample } });
    });
  }

  function cancel() {
    void perform(async () => {
      if (runId && isActive) await cancelRun(runId);
      if (card.kept) {
        onChange({ ...card, ...card.keptSettings, attempt: { runId: card.kept.run_id, sample: false } });
        setEditing(false);
      } else {
        onRemove();
      }
    });
  }

  function keep() {
    if (!runId) return;
    void perform(async () => {
      const kept = await keepRun(runId);
      onChange({ ...card, kept, keptSettings: {
        collection: card.collection, model: card.model, tool: card.tool,
        source: card.source, sourceCard: card.sourceCard,
      } });
      setEditing(false);
      await client.invalidateQueries({ queryKey: ["dashboard-tables", card.collection] });
      await client.invalidateQueries({ queryKey: ["dashboard-answer-tables", card.collection] });
    });
  }

  const result = run.data?.result;
  const ranSample = card.attempt?.sample && run.data?.status === "done";
  const status = busy ? "Working" : isActive ? (run.data?.status === "queued" ? "Queued" : "Running")
    : keptCurrent ? "Kept" : result ? (card.attempt?.sample ? "Sample" : "Ready to keep")
    : run.data?.status === "error" ? "Needs attention" : "Draft";

  return <Paper id={`dashboard-card-${card.id}`} component="section" aria-labelledby={`dashboard-title-${card.id}`}
    tabIndex={-1} variant="outlined" sx={{ overflow: "hidden", scrollMarginTop: 96 }}>
    <Stack direction="row" spacing={1.25} alignItems="center" sx={{ px: 2, py: 1.4, bgcolor: "background.paper" }}>
      <Box sx={{ display: "grid", placeItems: "center", width: 34, height: 34, flexShrink: 0,
        borderRadius: 1, bgcolor: "action.hover", color: "primary.dark" }}><Icon fontSize="small" /></Box>
      <Box sx={{ minWidth: 0, flex: 1 }}>
        <Typography id={`dashboard-title-${card.id}`} variant="subtitle1" component="h2" fontWeight={750}
          sx={{ lineHeight: 1.25, overflowWrap: "anywhere" }}>{card.tool.title || toolLabels[card.tool.kind]}</Typography>
      </Box>
      <Chip size="small" label={status} color={keptCurrent ? "success" : "default"} variant="outlined" />
      <Button size="small" disabled={isActive || busy} onClick={() => setEditing(!editing)}>{editing ? "Hide settings" : "Settings"}</Button>
    </Stack>
    {(isActive || busy) && <LinearProgress aria-label="Tool progress" />}
    <Divider />
    <Stack spacing={1.5} sx={{ p: 2 }}>
      {editing && <Box component="fieldset" disabled={isActive || busy} sx={{ minWidth: 0, m: 0, p: 0, border: 0 }}>
        <Stack spacing={1.4}>
          <Stack direction={{ xs: "column", sm: "row" }} spacing={1}>
            <TextField size="small" label="Tool name" value={card.tool.title} sx={{ flex: 1 }}
              slotProps={{ htmlInput: { maxLength: 100 } }}
              onChange={event => change({ tool: { ...card.tool, title: event.target.value } })} />
            <Box sx={{ flex: 1 }}><ScopePicker value={{ scope_type: "collection", collection_id: card.collection }}
              allowedTypes={["collection"]} disabled={isActive || busy}
              onChange={scope => change({ collection: scope.scope_type === "collection" ? scope.collection_id : "",
                source: "", sourceCard: undefined })} /></Box>
          </Stack>
          <Stack direction={{ xs: "column", sm: "row" }} spacing={1}>
            {!isExtraction && <TextField select size="small" label="Input table" value={source}
              disabled={!card.collection || tables.isPending || isActive || busy} sx={{ flex: 1 }}
              onChange={event => change({ source: event.target.value, sourceCard: undefined })}>
              <MenuItem value="">Choose a kept table</MenuItem>
              {source && !tables.data?.some(table => table.filename === source) && <MenuItem value={source}>Selected table</MenuItem>}
              {tables.data?.map(table => <MenuItem key={table.filename} value={table.filename}>{table.title}</MenuItem>)}
            </TextField>}
            {card.tool.kind !== "filter" && <TextField select size="small" label="Writing model" value={effectiveModel}
              sx={{ minWidth: 220, flex: 1 }} disabled={isActive || busy}
              onChange={event => change({ model: event.target.value })}>
              <MenuItem value="">{catalog.models.length ? "Choose a model" : "No chat model configured"}</MenuItem>
              {effectiveModel && !catalog.models.some(model => model.alias === effectiveModel) && <MenuItem value={effectiveModel}>Previous connection</MenuItem>}
              {catalog.models.map(model => <MenuItem key={model.alias} value={model.alias}>{model.model} · {model.alias}</MenuItem>)}
            </TextField>}
          </Stack>
          {waitingFor && !source && <Alert severity="info">Run and keep “{waitingFor}” to use its rows here.</Alert>}
          {tables.isError && <Alert severity="warning">{errorMessage(tables.error)}</Alert>}
          <ToolSettings tool={card.tool} table={tables.data?.find(table => table.filename === source)}
            onChange={tool => change({ tool })} />
        </Stack>
      </Box>}
      {run.data?.progress && isActive && <Typography variant="body2" role="status">
        {run.data.progress.completed} / {run.data.progress.documents} documents processed
      </Typography>}
      {error && <Alert severity="error">{error}</Alert>}
      {run.isError && !error && <Alert severity="error">{errorMessage(run.error)}</Alert>}
      {run.data?.error && !error && <Alert severity="error">{run.data.error}</Alert>}
      {lastReview && lastReview.stale_rows > 0 && <Alert severity="warning">
        {lastReview.stale_rows} stale or removed rows excluded. Redo their extraction to use current evidence.
      </Alert>}
      {result && <ResultView result={result} />}
      {keptCurrent && result?.artifact_type === "table" && card.kept && <Stack direction="row" gap={1} flexWrap="wrap">
        <Button size="small" onClick={() => onFollowUp("filter", card.kept!.filename)}>Search these rows</Button>
        <Button size="small" onClick={() => onFollowUp("summarize", card.kept!.filename)}>Summarize these rows</Button>
      </Stack>}
    </Stack>
    <Divider />
    <Stack direction="row" gap={1} flexWrap="wrap" justifyContent="flex-end" sx={{ px: 2, py: 1.15, bgcolor: "action.hover" }}>
      <Button size="small" disabled={busy || keptCurrent} color="inherit" onClick={cancel}>Cancel</Button>
      <Button size="small" startIcon={<RestartAltOutlined fontSize="small" />} disabled={busy || isActive || !runId || !eligible}
        onClick={() => start(Boolean(card.attempt?.sample))}>Redo</Button>
      {(!runId || ranSample) && <Button size="small" disabled={busy || isActive || !eligible} variant="outlined"
        onClick={() => start(isExtraction && !ranSample)}>{isExtraction ? ranSample ? "Run collection" : "Preview 3 documents" : "Run tool"}</Button>}
      <Button size="small" startIcon={<CheckOutlined fontSize="small" />} variant="contained"
        disabled={busy || !result || Boolean(card.attempt?.sample) || keptCurrent} onClick={keep}>Keep</Button>
    </Stack>
    <Dialog open={Boolean(review)} onClose={() => setReview(undefined)} maxWidth="sm" fullWidth>
      <DialogTitle>{review?.connection?.remote ? "Confirm remote model use" : "Review this run"}</DialogTitle>
      {review && <DialogContent dividers>
        <Stack spacing={1}>
          {review.connection && <Typography variant="body2">Model: {review.connection.model} · {review.connection.destination}</Typography>}
          <Typography variant="body2">
            {isExtraction ? `${review.inputs.length} of ${review.documents} documents · ` : ""}
            {review.calls} model {review.calls === 1 ? "call" : "calls"}
            {review.matched_rows !== null
              ? ` · ${review.matched_rows} current ${review.matched_rows === 1 ? "row" : "rows"}` : ""}
          </Typography>
          {review.missing_text > 0 && <Typography variant="body2">
            {review.missing_text} {review.missing_text === 1 ? "document has" : "documents have"} no preferred text.
          </Typography>}
          {review.stale_rows > 0 && <Typography variant="body2">{review.stale_rows} stale or removed rows excluded.</Typography>}
          {review.inputs.length > 0 && <details>
            <summary>Documents and text coverage</summary>
            <Box component="ul" sx={{ pl: 2.5, fontSize: "0.85rem" }}>
              {review.inputs.map((input, index) => <li key={index}>
                {input.document} · {input.characters.toLocaleString()} characters · {input.passages} passages
              </li>)}
            </Box>
          </details>}
          {review.summary_rows.length > 0 && <details>
            <summary>Derived fields and quotes</summary>
            {review.summary_rows.map((row, index) => <Box key={index} sx={{ py: 1 }}>
              <Typography variant="subtitle2">{row.document}</Typography>
              {row.fields.map(field => <Typography key={field.evidence_id} variant="body2" sx={{ my: 0.5 }}>
                {field.field}: {String(field.value)} · “{field.quote}”
              </Typography>)}
            </Box>)}
          </details>}
        </Stack>
      </DialogContent>}
      <DialogActions>
        <Button onClick={() => setReview(undefined)}>Cancel</Button>
        <Button onClick={confirmRun} variant="contained">{review?.connection?.remote ? "Send and run" : "Run"}</Button>
      </DialogActions>
    </Dialog>
  </Paper>;
}
