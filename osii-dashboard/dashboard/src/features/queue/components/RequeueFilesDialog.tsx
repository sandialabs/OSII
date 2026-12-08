import { useState } from "react";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle, Stack, Typography } from "@mui/material";
import { useMutation } from "@tanstack/react-query";
import { createProcessingRun } from "../../../api/queue";
import { ProcessingFlowSelect, useProcessingFlows } from "./ProcessingFlowSelect";

export function RequeueFilesDialog({ files, onClose, onQueued }: {
  files: ReadonlyMap<string, string>;
  onClose: () => void;
  onQueued: (runId: string) => void;
}) {
  const flows = useProcessingFlows();
  const [choice, setChoice] = useState("");
  const flow = flows.data?.flows.find(item => item.id === choice)
    ?? flows.data?.flows.find(item => item.id === (flows.data?.default_flow_id ?? "bundled"))
    ?? flows.data?.flows[0];
  const job = useMutation({
    mutationFn: () => createProcessingRun({
      queue_paths: [...files.keys()], include_subfolders: false, workflow: "intake",
      processing_flow_id: flow?.id, extract_mode: "reprocess", max_files: 10_000,
    }),
    onSuccess: run => onQueued(run.id),
  });
  return <Dialog open onClose={job.isPending ? undefined : onClose} fullWidth maxWidth="xs">
    <DialogTitle>Requeue {files.size} {files.size === 1 ? "file" : "files"}</DialogTitle>
    <DialogContent>
      <Stack spacing={1} sx={{ pt: 1 }}>
        <Typography variant="body2">Start a new run using this processing flow.</Typography>
        <ProcessingFlowSelect value={flow?.id ?? ""} onChange={setChoice} />
        {flows.error && <Alert severity="error">{flows.error.message}</Alert>}
        {job.error && <Alert severity="error">{job.error.message}</Alert>}
        {files.size > 10_000 && <Alert severity="warning">Select up to 10,000 files per run.</Alert>}
      </Stack>
    </DialogContent>
    <DialogActions>
      <Button disabled={job.isPending} onClick={onClose}>Cancel</Button>
      <Button variant="contained" disabled={!flow || job.isPending || files.size > 10_000}
        onClick={() => job.mutate()}>{job.isPending ? "Queueing…" : "Queue files"}</Button>
    </DialogActions>
  </Dialog>;
}
