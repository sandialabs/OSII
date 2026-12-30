import { useState } from "react";
import { alpha, Box, Chip, IconButton, Popover, Stack, Tooltip, Typography } from "@mui/material";
import HelpOutline from "@mui/icons-material/HelpOutline";
import CheckRounded from "@mui/icons-material/CheckRounded";
import ErrorOutline from "@mui/icons-material/ErrorOutline";
import WarningAmberRounded from "@mui/icons-material/WarningAmberRounded";
import Schedule from "@mui/icons-material/Schedule";
import PauseCircleOutline from "@mui/icons-material/PauseCircleOutline";
import PlayCircleOutline from "@mui/icons-material/PlayCircleOutline";
import Replay from "@mui/icons-material/Replay";
import Block from "@mui/icons-material/Block";
import RemoveRounded from "@mui/icons-material/RemoveRounded";
import SkipNext from "@mui/icons-material/SkipNext";
import { processingStatus } from "../../../domain/processingRun";
import type { QueueRow, QueueStage } from "../../../api/queue";

export const stageTitles: Record<QueueStage, string> = {
  scan: "Metadata scan", extraction: "Extraction", enrichment: "Enrichment", analysis: "Analysis", synthesis: "Synthesis", embedding: "Embeddings",
};

const stages = {
  done: [CheckRounded, "success.dark"], reused: [Replay, "success.dark"],
  error: [ErrorOutline, "error.main"], partial: [WarningAmberRounded, "warning.dark"],
  blocked: [Block, "warning.dark"], paused: [PauseCircleOutline, "warning.dark"],
  pausing: [PauseCircleOutline, "warning.dark"], metadata_only: [WarningAmberRounded, "warning.dark"],
  running: [PlayCircleOutline, "info.main"], pending: [Schedule, "info.main"],
  queued: [Schedule, "info.main"], staged: [Schedule, "info.main"],
  skipped: [SkipNext, "text.secondary"], cancelling: [Block, "text.secondary"], cancelled: [Block, "text.secondary"],
} as const;

export function statusLabel(status: string) {
  return status === "blocked" ? "Blocked" : processingStatus(status);
}

export function QueueStageMark({ stage, step }: { stage: QueueStage; step: QueueRow["stages"][QueueStage] }) {
  const [Icon, color] = stages[step?.status as keyof typeof stages] ?? [RemoveRounded, "text.disabled"];
  const label = [stageTitles[stage], step ? statusLabel(step.status) : "Not run", step?.processor].filter(Boolean).join(" · ");
  return <Tooltip title={label} disableInteractive>
    <Box component="span" role="img" aria-label={label} sx={{ display: "flex", height: 27, alignItems: "center", justifyContent: "center", color }}>
      <Icon sx={{ fontSize: step ? 17 : 12, opacity: step ? 1 : 0.55 }} />
    </Box>
  </Tooltip>;
}

export function QueueHelp({ canScan }: { canScan: boolean }) {
  const [anchor, setAnchor] = useState<HTMLButtonElement | null>(null);
  return <>
    <IconButton size="small" aria-label="Queue help" aria-expanded={Boolean(anchor)}
      onClick={event => setAnchor(event.currentTarget)}><HelpOutline sx={{ fontSize: 17 }} /></IconButton>
    <Popover open={Boolean(anchor)} anchorEl={anchor} onClose={() => setAnchor(null)}
      anchorOrigin={{ vertical: "bottom", horizontal: "left" }}>
      <Stack role="region" aria-label="Reading the queue" spacing={1} sx={{ width: 340, maxWidth: "calc(100vw - 32px)", p: 1.5 }}>
        <Typography variant="body2"><strong>Current</strong> shows active runs and the latest result per target and process. Select a run count for earlier attempts, or <strong>History</strong> for all runs.</Typography>
        {canScan && <Typography variant="body2"><strong>Queue library scan</strong> lists files without reading their contents. Pause or resume here. After reconnecting a drive, retry unfinished folders.</Typography>}
        <Typography variant="body2">Open a name for its run report. Use <strong>⋯</strong> to see processors, retry a run or start a new step.</Typography>
        <Box sx={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 0.5 }}>
          {["done", "reused", "running", "queued", "paused", "skipped", "error", "blocked", "partial", "cancelled"].map(key => {
            const [Icon, color] = stages[key as keyof typeof stages];
            return <Stack direction="row" alignItems="center" spacing={0.5} key={key}>
              <Icon sx={{ fontSize: 17, color }} /><Typography variant="caption">{key === "partial" ? "Partial result" : statusLabel(key)}</Typography>
            </Stack>;
          })}
        </Box>
        <Typography variant="body2">A dash means no result was recorded for that step. Filter by <strong>Step</strong> to check its status independently.</Typography>
      </Stack>
    </Popover>
  </>;
}

export function QueueStatus({ status }: { status: string }) {
  const color = status === "done" || status === "reused" ? "success"
    : status === "error" ? "error"
    : ["partial", "blocked", "paused", "metadata_only"].includes(status) ? "warning"
    : ["running", "queued", "pending", "pausing"].includes(status) ? "info" : "default";
  return <Chip size="small" color={color} label={statusLabel(status)}
    sx={theme => ({
      height: 19, borderRadius: 1, fontSize: "0.71rem", fontWeight: 600,
      "& .MuiChip-label": { px: 0.8 },
      ...(color !== "default" && theme.palette.mode === "light" && {
        bgcolor: alpha(theme.palette[color].main, 0.1), color: theme.palette[color].dark,
      }),
    })} />;
}
