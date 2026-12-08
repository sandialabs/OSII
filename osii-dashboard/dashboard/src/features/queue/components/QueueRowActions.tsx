import { useEffect, useRef } from "react";
import { Box, Button, IconButton, Paper, Stack, Tooltip, Typography } from "@mui/material";
import Close from "@mui/icons-material/Close";
import OpenInNew from "@mui/icons-material/OpenInNew";
import Subject from "@mui/icons-material/Subject";
import { Link } from "react-router-dom";
import type { QueueControl, QueueRow, QueueStage } from "../../../api/queue";
import { isActiveRun } from "../../../domain/workflow";
import { buildFileRoute, buildRunRoute } from "../../../utils/routes";
import { QueueActionMap, useQueueActions, type QueueTarget } from "./QueueActionMap";

const controls: Record<QueueControl, string> = {
  pause: "Pause run", resume: "Resume run", cancel: "Cancel run", retry: "Retry run",
  "retry-reading": "Retry reading in run", "retry-synthesis": "Retry synthesis in run",
  "retry-enrichment": "Retry enrichment in run", "retry-embeddings": "Retry embeddings in run",
};

export function QueueRowActions({ row, disabled, onChoose, onControl, onClose }: {
  row: QueueRow;
  disabled: boolean;
  onChoose: (target: QueueTarget, stage: QueueStage) => void;
  onControl: (control: QueueControl) => void;
  onClose: () => void;
}) {
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => { panel.current?.focus(); }, [row.id]);
  const target = { name: row.target, kind: row.kind, scope: row.scope, path: row.path };
  const busy = isActiveRun(row.run_status) || ["paused", "staged"].includes(row.run_status);
  const { actions } = useQueueActions(target, busy);
  return <Paper ref={panel} id="queue-row-actions" component="section" variant="outlined" tabIndex={-1}
    aria-label={`Actions for ${row.target}`} onKeyDown={event => { if (event.key === "Escape") onClose(); }}
    sx={{ px: 0.75, py: 0.375, flexShrink: 0, borderColor: "primary.light", bgcolor: "action.hover" }}>
    <Stack direction="row" alignItems="center" gap={0.75} flexWrap="wrap">
      <Typography variant="body2" fontWeight={700} noWrap title={row.location || row.target}
        sx={{ maxWidth: { xs: "calc(100% - 90px)", sm: 180 } }}>{row.target}</Typography>
      <Box sx={{ order: { xs: 2, sm: 0 }, flexBasis: { xs: "100%", sm: "auto" } }}>
        <QueueActionMap actions={actions} disabled={disabled} onChoose={stage => onChoose(target, stage)} />
      </Box>
      {row.controls.length > 0 && <Stack direction="row" gap={0.25} flexWrap="wrap" role="group" aria-label="Run controls"
        sx={{ order: { xs: 3, sm: 0 } }}>
        {row.controls.map(control => <Button key={control} size="small" disabled={disabled}
          color={control === "cancel" ? "error" : "secondary"} onClick={() => onControl(control)} sx={{ minWidth: 0, py: 0 }}>
          {controls[control]}
        </Button>)}
      </Stack>}
      <Stack direction="row" gap={0.125} sx={{ ml: "auto", order: { xs: 1, sm: 0 } }}>
        {row.scope?.scope_type === "object" && <Tooltip title="Open file" describeChild disableInteractive>
          <IconButton size="small" component={Link} to={buildFileRoute({ fileId: row.scope.file_id })} aria-label="Open file">
            <OpenInNew sx={{ fontSize: 16 }} />
          </IconButton>
        </Tooltip>}
        <Tooltip title="Open run" describeChild disableInteractive>
          <IconButton size="small" component={Link} to={buildRunRoute(row.run_id)} aria-label="Open run">
            <Subject sx={{ fontSize: 16 }} />
          </IconButton>
        </Tooltip>
        <Tooltip title="Close actions" describeChild disableInteractive>
          <IconButton size="small" aria-label="Close actions" onClick={onClose}><Close sx={{ fontSize: 16 }} /></IconButton>
        </Tooltip>
      </Stack>
    </Stack>
  </Paper>;
}
