import { useState } from "react";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle, Stack, Typography } from "@mui/material";
import FolderOpenOutlined from "@mui/icons-material/FolderOpenOutlined";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { startMetadataScan, type QueueControl, type ScanJob } from "../../../api/queue";
import { isActiveRun } from "../../../domain/workflow";
import { buildRunRoute } from "../../../utils/routes";
import { statusLabel } from "./QueueStatus";

export function ScanButton({ source, job }: { source: string; job?: ScanJob | null }) {
  const [open, setOpen] = useState(false);
  const client = useQueryClient();
  const interrupted = job?.run_status === "error";
  const start = useMutation({
    mutationFn: startMetadataScan,
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["processing-runs"] });
      setOpen(false);
    },
  });
  const close = () => {
    if (!start.isPending) {
      start.reset();
      setOpen(false);
    }
  };
  if (isActiveRun(job?.run_status) || job?.run_status === "paused") return null;
  return <>
    <Button variant={interrupted ? "text" : "outlined"} size="small" color="secondary" sx={{ py: 0.25 }} startIcon={<FolderOpenOutlined />}
      onClick={() => setOpen(true)}>{interrupted ? "New scan" : "Queue library scan"}</Button>
    <Dialog maxWidth="xs" open={open} onClose={close} aria-labelledby="scan-library-title">
      <DialogTitle id="scan-library-title">Queue a library scan</DialogTitle>
      <DialogContent>
        <Stack spacing={1.5}>
          <Typography variant="body2" fontWeight={650} sx={{ overflowWrap: "anywhere" }}>{source}</Typography>
          <Typography variant="body2">List names, sizes and dates in the background. File contents stay unread.</Typography>
          <Typography variant="body2">OSII saves progress after each folder. You can leave this page or pause the scan. If the drive disconnects, reconnect it and retry unfinished folders in Queue.</Typography>
          {interrupted && <Alert severity="warning">A new scan starts from the beginning. To keep your progress, cancel and retry the existing scan.</Alert>}
        </Stack>
        {start.isError && <Alert severity="error">{start.error.message}</Alert>}
      </DialogContent>
      <DialogActions>
        <Button color="secondary" onClick={close} disabled={start.isPending}>Cancel</Button>
        <Button variant="contained" color="secondary" onClick={() => start.mutate()} disabled={start.isPending}>
          {start.isPending ? "Queueing…" : "Add to Queue"}
        </Button>
      </DialogActions>
    </Dialog>
  </>;
}

export function ScanProgress({ job, disabled, onControl }: {
  job: ScanJob; disabled: boolean; onControl: (control: QueueControl) => void;
}) {
  const interrupted = job.run_status === "error";
  const control = (["retry", "resume", "pause"] as const).find(action => job.controls.includes(action));
  const labels = { pause: "Pause scan", resume: "Resume scan", retry: "Retry unfinished folders" };
  const files = job.file_count ?? 0;
  return <Stack component="section" aria-label="Library scan" direction="row" alignItems="center" flexWrap="wrap"
    columnGap={1.5} sx={{ bgcolor: "action.hover", borderRadius: 1, px: 1.5, py: .5,
      ...(interrupted && { borderLeft: 4, borderColor: "warning.main" }) }}>
    <Stack sx={{ mr: "auto" }}>
      <Typography variant="body2" role="status">
        <strong>Library scan · {interrupted ? "Interrupted" : statusLabel(job.run_status)}</strong>
        {" · "}{files.toLocaleString()} {files === 1 ? "file" : "files"} · {job.folders.toLocaleString()} {job.folders === 1 ? "folder" : "folders"}
      </Typography>
      {interrupted && <Typography variant="body2">Check the drive connection and folder access. Completed folders are saved.</Typography>}
    </Stack>
    <Button component={Link} size="small" color="secondary" to={buildRunRoute(job.run_id)}>View scan</Button>
    {job.run_status === "done" && <Button component={Link} size="small" color="secondary"
      to={"/browse?scan=" + encodeURIComponent(job.run_id)}>View inventory</Button>}
    {control && <Button variant={control === "pause" ? "outlined" : "contained"} color="secondary" size="small"
      disabled={disabled} onClick={() => onControl(control)}>{labels[control]}</Button>}
  </Stack>;
}
