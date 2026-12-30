import { usePageWindow } from "../../hooks/usePageWindow";
import { useState } from "react";
import { Alert, Box, Button, Checkbox, Dialog, DialogActions, DialogContent, DialogTitle, Divider,
  FormControlLabel, LinearProgress, MenuItem, Stack, TextField, Typography } from "@mui/material";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { queueMetadata, reviewMetadata } from "../../api/scopes";
import type { LibraryMetadataSource } from "../../api/types";
import { buildRunRoute } from "../../utils/routes";

type Props = {
  field: string; heading: string; label?: string; onClose: () => void;
  sources: LibraryMetadataSource[]; sourceLabel: (source: LibraryMetadataSource) => string;
};

export function MetadataReview({ field, heading, label, onClose, sources, sourceLabel }: Props) {
  const client = useQueryClient();
  const [only, setOnly] = useState("all");
  const [previous, setPrevious] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Record<string, string>>({});
  const [choice, setChoice] = useState("");
  const params = new URLSearchParams({ field, only, offset: String(offset) });
  if (label) params.set("label", label);
  if (previous) params.set("model", previous);
  const { data, isPending, error, refetch } = useQuery({
    queryKey: ["metadata-review", params.toString()], queryFn: () => reviewMetadata(params),
    gcTime: 0, staleTime: Infinity, retry: false,
  });
  const models = data?.models ?? [];
  const model = choice || models.find(m => m.id === data?.default_chat)?.id || (models.length === 1 ? models[0].id : "");
  const job = useMutation({
    mutationFn: () => queueMetadata(field, model, selected),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["processing-runs"] });
      void client.invalidateQueries({ queryKey: ["queue"] });
    },
  });
  const locked = job.isPending || !!job.data;
  const suggestions = usePageWindow({
    queryKey: ["metadata-review", params.toString()], start: offset,
    initial: { rows: data?.items ?? [], next: data && offset + data.limit < data.total ? offset + data.limit : null },
    previous: position => position > 0 && data ? Math.max(0, position - data.limit) : null,
    load: async position => {
      const next = new URLSearchParams(params);
      next.set("offset", String(position));
      const result = await reviewMetadata(next);
      return { rows: result.items, next: position + result.limit < result.total ? position + result.limit : null };
    },
  });
  const { rows, offset: shown } = suggestions.current;
  const eligible = rows.filter(row => row.revision);
  const count = Object.keys(selected).length;
  const checked = eligible.filter(row => selected[row.file_id]).length;
  const page = (next: number) => { setOffset(next); setSelected({}); job.reset(); };
  function close() {
    if (job.isPending) return;
    if (job.data?.queued.length) void client.invalidateQueries({ queryKey: ["scopes", "overview"] });
    onClose();
  }
  return <Dialog open onClose={close} fullWidth maxWidth="md" aria-labelledby="metadata-sources-title">
    <DialogTitle id="metadata-sources-title" sx={{ py: 1.5, overflowWrap: "anywhere" }}>{heading}</DialogTitle>
    <Stack direction="row" gap={1} flexWrap="wrap" alignItems="center" sx={{ px: 3, pb: 1 }}>
      {sources.map(source => <Stack key={JSON.stringify(source)} direction="row" gap={0.6}>
        <Typography variant="body2">{sourceLabel(source)}</Typography>
        <strong>{source.count}</strong>
      </Stack>)}
      {!label && <>
        <TextField select size="small" label="Previous model or processor" value={previous} disabled={locked}
          onChange={e => { setPrevious(e.target.value); page(0); }} sx={{ flex: "2 1 200px" }}
          slotProps={{ select: { displayEmpty: true }, inputLabel: { shrink: true } }}>
          <MenuItem value="">All models and processors</MenuItem>
          {Object.entries(data?.previous_models ?? {}).map(([name, n]) =>
            <MenuItem key={name} value={name}>{name} ({n})</MenuItem>)}
          {previous && !data?.previous_models[previous] && <MenuItem value={previous}>{previous}</MenuItem>}
        </TextField>
        <TextField select size="small" label="Suggestions" value={only} disabled={locked}
          onChange={e => { setOnly(e.target.value); setPrevious(""); page(0); }} sx={{ flex: "1 1 150px" }}>
          <MenuItem value="all">All suggestions</MenuItem>
          <MenuItem value="unquoted">No source quote</MenuItem>
        </TextField>
      </>}
    </Stack>
    {isPending && <LinearProgress aria-label="Loading saved metadata" />}
    {data && <Stack direction="row" alignItems="center" flexWrap="wrap" sx={{ px: 3, gap: 1 }}>
      {eligible.length > 0 && <FormControlLabel label="Select page" control={<Checkbox size="small" disabled={locked || (checked < eligible.length && count - checked + eligible.length > data.limit)}
        checked={checked === eligible.length} indeterminate={checked > 0 && checked < eligible.length}
        onChange={(_, value) => {
          const next = { ...selected };
          for (const row of eligible) {
            if (value) next[row.file_id] = row.revision!;
            else delete next[row.file_id];
          }
          setSelected(next);
        }} />} />}
      <Typography variant="body2" color="text.secondary">
        {data.total > 0 ? `${shown + 1}–${shown + rows.length} of ${data.total}` : "No matching suggestions"}
      </Typography>
      {data.total > data.limit && <>
        <Button size="small" onClick={() => { suggestions.reset(); setOffset(shown - data.limit); }} disabled={!shown || locked}>Previous</Button>
        <Button size="small" onClick={() => { suggestions.reset(); setOffset(shown + data.limit); }} disabled={shown + rows.length >= data.total || locked}>Next</Button>
      </>}
    </Stack>}
    {suggestions.warning}
    {count === data?.limit && <Typography variant="caption" sx={{ px: 3 }}>Up to {count} files per run</Typography>}
    <DialogContent {...suggestions.scroll} dividers sx={{ p: 0 }}>
      {error && <Alert severity="error" action={<Button onClick={() => void refetch()}>Retry</Button>}>{error.message}</Alert>}
      <Stack divider={<Divider />}>{suggestions.pages.flatMap(chunk => chunk.rows.map(row => {
        const path = row.source_relpath;
        const run = job.data?.queued.find(q => q.file_id === row.file_id);
        const issue = job.data?.failed.find(q => q.file_id === row.file_id);
        return <Stack direction="row" key={row.file_id} data-page={chunk.offset} alignItems="flex-start" sx={{
          pl: 1.6, pr: 3, py: 0.8, bgcolor: selected[row.file_id] ? "action.selected" : undefined,
        }}>
          <Box sx={{ width: 40, flexShrink: 0 }}>
            {row.revision && <Checkbox size="small" checked={!!selected[row.file_id]} disabled={locked || (!selected[row.file_id] && count === data?.limit)}
              slotProps={{ input: { "aria-label": "Select " + path } }} onChange={(_, checked) => {
                const next = { ...selected };
                if (checked) next[row.file_id] = row.revision!;
                else delete next[row.file_id];
                setSelected(next);
              }} />}
          </Box>
          <Stack sx={{ minWidth: 0, flex: 1, overflowWrap: "anywhere" }}>
            <Typography variant="body2"><Link to={`/files/${encodeURIComponent(row.file_id)}`}>{path}</Link></Typography>
            <Typography variant="body2">
              <strong>{row.value}</strong> · {row.kind === "ai" ? row.model || "Model unrecorded" : sourceLabel({ ...row, count: 1 })}
              {row.processor && <Typography component="span" variant="caption" color="text.secondary"> · {row.processor}</Typography>}
            </Typography>
            {row.kind === "ai" && <Typography variant="body2" color="text.secondary">
              {row.evidence ? `“${row.evidence}”` : "No source quote saved."}
              {row.qualifier && row.qualifier !== row.value && " " + row.qualifier}
              {row.reviewed && " Saved with manual edits."}
            </Typography>}
            {issue && <Typography color="error" variant="body2">{issue.error}</Typography>}
          </Stack>
          {run && <Button size="small" component={Link} to={buildRunRoute(run.run_id)}>View run</Button>}
        </Stack>;
      }))}</Stack>
    </DialogContent>
    {job.error && <Alert severity="error">{job.error.message}</Alert>}
    {!job.data && eligible.length > 0 && <Stack sx={{ px: 3, pt: 1 }}>
      <Typography variant="caption">Refreshes all suggested fields from saved text. Skips reviewed files, OCR and indexing.</Typography>
    </Stack>}
    <DialogActions sx={{ flexWrap: "wrap", gap: 1, px: 3, py: 1.5 }}>
      {job.data ? <>
        <Typography role="status" variant="body2">{job.data.queued.length} queued · {job.data.failed.length} failed to queue</Typography>
        <Button component={Link} to="/queue">Open Queue</Button>
      </> : (eligible.length > 0 || count > 0) && (models.length ? <>
        <TextField select size="small" label="Rerun with" value={model} disabled={locked} sx={{ flex: "1 1 240px", minWidth: 0 }}
          onChange={e => setChoice(e.target.value)}>
          {models.map(m => <MenuItem key={m.id} value={m.id}>{m.label}</MenuItem>)}
        </TextField>
        <Button variant="contained" disabled={!model || !count || locked} onClick={() => job.mutate()}>
          {job.isPending ? "Queueing…" : `Queue metadata (${count})`}
        </Button>
      </> : <Button component={Link} to="/services">Connect a chat model</Button>)}
      <Button onClick={close} disabled={job.isPending}>Close</Button>
    </DialogActions>
  </Dialog>;
}
