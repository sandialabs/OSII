import { AskSources } from "../../../components/discovery/AskSources";
import { useState } from "react";
import { Box, Button, Divider, IconButton, Popover, Stack, Tooltip, Typography } from "@mui/material";
import Close from "@mui/icons-material/Close";
import { Link, useLocation } from "react-router-dom";
import type { QueueControl, QueueRow } from "../../../api/queue";
import { sourceExtension } from "../../../domain/fileCompatibility";
import { isActiveRun } from "../../../domain/workflow";
import { buildFileRoute, buildRunRoute } from "../../../utils/routes";
import { QueueActionMap, useQueueActions, type QueueChoice, type QueueTarget } from "./QueueActionMap";
import { QueueStageMark, QueueStatus, stageTitles, statusLabel } from "./QueueStatus";

const controls: Record<QueueControl, string> = {
  pause: "Pause run", resume: "Resume run", cancel: "Cancel run", retry: "Retry run",
  "retry-reading": "Retry reading in run", "retry-synthesis": "Retry summaries in run",
  "retry-enrichment": "Retry enricher in run", "retry-embeddings": "Retry embeddings in run",
};

export function QueueRowActions({ row, anchor, disabled, onChoose, onControl, onClose }: {
  row: QueueRow;
  anchor: HTMLElement;
  disabled: boolean;
  onChoose: (target: QueueTarget, choice: QueueChoice) => void;
  onControl: (control: QueueControl) => void;
  onClose: () => void;
}) {
  const { search: queueSearch } = useLocation();
  const [confirmCancel, setConfirmCancel] = useState(false);
  const target = { name: row.target, kind: row.kind, scope: row.scope, path: row.path };
  const extension = row.kind === "object" ? sourceExtension(row.path ?? row.target) : undefined;
  const busy = isActiveRun(row.run_status) || ["paused", "staged"].includes(row.run_status);
  const { actions } = useQueueActions(target, busy);
  const problem = ["error", "blocked", "partial"].includes(row.status);
  return <Popover open anchorEl={anchor} onClose={onClose}
    anchorOrigin={{ vertical: "bottom", horizontal: "left" }}
    slotProps={{ paper: { sx: { width: 480, maxWidth: "calc(100vw - 32px)", p: 1.5 } } }}>
    <Stack id="queue-row-actions" component="section" aria-label={`Actions for ${row.target}`} spacing={1}
      sx={{ "& .MuiButton-root": { textTransform: "none" } }}>
      <Stack direction="row" alignItems="center" spacing={1}>
        <Typography fontWeight={700} sx={{ flex: 1, overflowWrap: "anywhere" }}>{row.target}</Typography>
        <QueueStatus status={row.status} />
        <IconButton size="small" aria-label="Close actions" onClick={onClose}><Close fontSize="small" /></IconButton>
      </Stack>
      {row.location && row.location !== row.target && <Typography variant="caption" color="text.secondary"
        sx={{ overflowWrap: "anywhere" }}>{row.location}</Typography>}
      <Stack direction="row" alignItems="center" gap={0.5} flexWrap="wrap">
        <Typography variant="body2" sx={{ mr: "auto", overflowWrap: "anywhere" }}>{row.tool}</Typography>
        {row.stages.scan && <AskSources scan={row.run_id} label="Ask about this scan" />}
        {row.scope?.scope_type === "object" && <Button size="small" color="secondary" component={Link}
          to={buildFileRoute({ fileId: row.scope.file_id })}>Open file</Button>}
        <Button size="small" variant="outlined" color="secondary" component={Link} state={{ queueSearch }} to={buildRunRoute(row.run_id)}>
          {row.stages.scan ? "View inventory" : problem ? "Run & diagnostics" : "Open run"}
        </Button>
      </Stack>
      {row.controls.length > 0 && <Box>
        {row.file_count && row.file_count > 1 ? <Typography variant="caption" color="text.secondary">
          Run controls · {row.file_count.toLocaleString()} files in this run
        </Typography> : null}
        <Stack direction="row" gap={0.5} flexWrap="wrap" role="group" aria-label="Run controls">
          {confirmCancel && row.controls.includes("cancel") ? <>
            <Button color="error" size="small" variant="contained" disabled={disabled} onClick={() => onControl("cancel")}>Confirm cancel run</Button>
            <Button size="small" onClick={() => setConfirmCancel(false)}>Go back</Button>
          </> : row.controls.map(control => <Button key={control} size="small" disabled={disabled}
            variant={control === "cancel" ? "text" : "contained"} color={control === "cancel" ? "error" : "secondary"}
            onClick={() => control === "cancel" ? setConfirmCancel(true) : onControl(control)}>
            {controls[control]}
          </Button>)}
        </Stack>
      </Box>}
      {!row.stages.scan && !(row.scope && "selection" in row.scope) && <>
      <Divider />
      <Stack direction="row" alignItems="center" justifyContent="space-between">
        <Typography variant="subtitle2">Processing steps</Typography>
        <Button component={Link} color="secondary" size="small" sx={{ py: 0 }}
          to={"/services?scope=" + row.kind + (extension ? "&ext=" + encodeURIComponent(extension) : "")}>Check services</Button>
      </Stack>
      <QueueActionMap actions={actions} disabled={disabled} onChoose={choice => onChoose(target, choice)}
        detail={stage => {
          const step = row.stages[stage];
          return <Stack direction="row" alignItems="center" gap={0.75} sx={{ flex: 1, minWidth: 0 }}>
            <QueueStageMark stage={stage} step={step} />
            <Box sx={{ minWidth: 0 }}>
              <Typography variant="body2">{stageTitles[stage]}</Typography>
              {step && <Tooltip title={step.processor ?? ""} disableInteractive>
                <Typography component="div" variant="caption" color="text.secondary" sx={{ overflowWrap: "anywhere" }}>
                  {[statusLabel(step.status), step.processor].filter(Boolean).join(" · ")}
                </Typography>
              </Tooltip>}
            </Box>
          </Stack>;
        }} />
      </>}
    </Stack>
  </Popover>;
}
