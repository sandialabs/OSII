import { ProgressiveList } from "../../../components/MoreRows";
import { useMemo, useState } from "react";
import { Alert, Box, Button, Checkbox, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, TextField, Stack, Typography } from "@mui/material";
import { useMutation } from "@tanstack/react-query";
import { createProcessingRun, type ScannedFile } from "../../../api/queue";
import { ProcessingFlowSelect, useProcessingFlows } from "./ProcessingFlowSelect";

export function RequeueFilesDialog({ files, onClose, onQueued, scan }: {
  scan?: { id: string; entries: ReadonlyMap<string, ScannedFile> };
  files: ReadonlyMap<string, string>;
  onClose: () => void;
  onQueued: (runId: string) => void;
}) {
  const flows = useProcessingFlows();
  const [choice, setChoice] = useState(scan ? "quick-start:local" : "");
  const [omitted, setOmitted] = useState<Set<string>>(new Set());
  const entries = useMemo(() => [...files], [files]);
  const count = files.size - omitted.size;
  const pageSize = 25;
  const flow = flows.data?.flows.find(item => item.id === choice)
    ?? flows.data?.flows.find(item => item.id === (flows.data?.default_flow_id ?? "bundled"))
    ?? flows.data?.flows[0];
  const selected = [...files.keys()].filter(path => !omitted.has(path));
  const job = useMutation({
    mutationFn: () => createProcessingRun({
      ...(scan ? { scan_run_id: scan.id, scan_entries: selected.map(key => scan.entries.get(key)) }
        : { queue_paths: selected, extract_mode: "reprocess", max_files: 10_000 }),
      include_subfolders: false, workflow: "intake", processing_flow_id: scan ? choice : flow?.id,
    }),
    onSuccess: run => onQueued(run.id),
  });
  return <Dialog open onClose={job.isPending ? undefined : onClose} fullWidth maxWidth="sm">
    <DialogTitle>{scan ? "Review" : "Requeue"} {files.size} {files.size === 1 ? "file" : "files"}</DialogTitle>
    <DialogContent>
      <Stack spacing={1} sx={{ pt: 1 }}>
        {scan ? <TextField label="Processing flow" size="small" select value={choice} onChange={e => setChoice(e.target.value)}>
          <MenuItem value="quick-start:local">Read files locally</MenuItem>
          {flows.data?.flows.map(f => <MenuItem value={f.id} key={f.id}>{f.name}</MenuItem>)}
        </TextField> : <ProcessingFlowSelect value={flow?.id ?? ""} onChange={setChoice} />}
        <Typography variant="subtitle2">New run · {count} of {files.size} selected</Typography>
        <Box sx={{ overflowY: "auto", maxHeight: "38vh" }}>
          <ProgressiveList items={entries} size={pageSize} render={([path, name]) =>
            <Stack key={path} component="label" direction="row" alignItems="center"
              sx={{ py: 0.25, borderTop: 1, borderColor: "divider", cursor: "pointer", "&:hover": { bgcolor: "action.hover" } }}>
              <Checkbox size="small" checked={!omitted.has(path)} disabled={job.isPending}
                inputProps={{ "aria-label": `Include ${scan ? name : path}` }}
                onChange={(_, checked) => setOmitted(current => {
                  const next = new Set(current);
                  if (checked) next.delete(path);
                  else next.add(path);
                  return next;
                })} />
              <Box sx={{ minWidth: 0, overflowWrap: "anywhere" }}>
                <Typography variant="body2" fontWeight={600}>{name}</Typography>
                {!scan && <Typography variant="caption" color="text.secondary">{path}</Typography>}
              </Box>
            </Stack>} />
        </Box>
        {flows.error && <Alert severity="error">{flows.error.message}</Alert>}
        {job.error && <Alert severity="error">{job.error.message}</Alert>}
        {count > 10_000 && <Alert severity="warning">Select up to 10,000 files per run.</Alert>}
      </Stack>
    </DialogContent>
    <DialogActions>
      <Button disabled={job.isPending} onClick={onClose}>Cancel</Button>
      <Button variant="contained" disabled={(!scan && !flow) || job.isPending || !count || count > 10_000}
        onClick={() => job.mutate()}>{job.isPending ? "Queueing…" : "Queue files"}</Button>
    </DialogActions>
  </Dialog>;
}
