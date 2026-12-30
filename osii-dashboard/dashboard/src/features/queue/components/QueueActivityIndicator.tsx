import { useId, useState } from "react";
import { Box, Button, Link as MuiLink, Popover, Stack, Typography } from "@mui/material";
import ExpandLess from "@mui/icons-material/ExpandLess";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { getQueueActivity } from "../../../api/queue";
import { buildRunRoute, QUEUE_ACTIVITY_PATH } from "../../../utils/routes";

export function QueueActivityIndicator({ floating = false }: { floating?: boolean }) {
  const [anchor, setAnchor] = useState<HTMLButtonElement | null>(null);
  const panelId = useId();
  const activity = useQuery({
    queryKey: ["processing-runs", "activity"],
    queryFn: ({ signal }) => getQueueActivity(signal),
    refetchInterval: query => {
      const data = query.state.data;
      if (data?.worker_available === false && query.state.dataUpdateCount < 4) return 2_000;
      return data && (data.running || data.queued) ? 4_000 : 30_000;
    },
    refetchIntervalInBackground: false,
    retry: false,
  });
  const data = activity.isError ? undefined : activity.data;
  if (!data && activity.isPending) return null;

  const running = data?.running ?? 0;
  const queued = data?.queued ?? 0;
  const paused = data?.paused ?? 0;
  const workerUnavailable = data?.worker_available === false && Boolean(running || queued);
  const label = !data ? "Queue status unavailable" : workerUnavailable ? "Worker unavailable" :
    running ? `${running} running` : queued ? `${queued} queued` : paused ? `${paused} paused` : "Queue idle";
  const tone = !data || workerUnavailable || (paused && !running && !queued) ? "warning.main" :
    running ? "success.main" : queued ? "info.main" : "text.disabled";
  const counts = [running && `${running} running`, queued && `${queued} queued`, paused && `${paused} paused`]
    .filter(Boolean).join(" · ");

  return <>
    <Box sx={floating ? {
      position: "fixed", right: { xs: 8, sm: 16 }, bottom: "max(8px, env(safe-area-inset-bottom))",
      zIndex: theme => theme.zIndex.drawer - 2,
    } : { flexShrink: 0 }}>
      <Button
        size="small" variant="outlined" color="inherit"
        aria-label={`Processing status, ${label}`} aria-expanded={Boolean(anchor)}
        aria-controls={anchor ? panelId : undefined}
        onClick={event => setAnchor(event.currentTarget)}
        sx={{
          minHeight: 28, py: 0, px: 1, gap: 0.625, borderRadius: 3, textTransform: "none",
          fontSize: "0.75rem", color: "text.secondary", borderColor: "divider", bgcolor: "background.paper",
          "&:hover": { bgcolor: "background.default" },
        }}
      >
        <Box aria-hidden="true" sx={{
          width: 7, height: 7, borderRadius: "50%",
          bgcolor: tone,
        }} />
        <span aria-live="polite">{label}</span>
        <ExpandLess sx={{ fontSize: 16 }} />
      </Button>
    </Box>
    <Popover open={Boolean(anchor)} anchorEl={anchor} onClose={() => setAnchor(null)}
      anchorOrigin={{ vertical: floating ? "top" : "bottom", horizontal: floating ? "right" : "left" }}
      transformOrigin={{ vertical: floating ? "bottom" : "top", horizontal: floating ? "right" : "left" }}
      slotProps={{ paper: { sx: { width: 300, maxWidth: "calc(100vw - 32px)" } } }}>
      <Stack id={panelId} component="section" aria-label="Processing activity" spacing={0.75} sx={{ p: 1.25 }}>
        <Stack direction="row" justifyContent="space-between" alignItems="center" gap={1}>
          <Typography variant="subtitle2">Processing activity</Typography>
          {floating && <MuiLink component={Link} to={QUEUE_ACTIVITY_PATH} variant="body2" onClick={() => setAnchor(null)}>
            Open Queue
          </MuiLink>}
        </Stack>
        {counts && <Typography variant="caption" color="text.secondary">{counts}</Typography>}
        {workerUnavailable && <Typography variant="body2" color="warning.dark">
          The worker is unavailable. Open Queue to recover interrupted runs.
        </Typography>}
        {!counts && <Typography variant="body2" color="text.secondary">
          {data ? "No active work" : "Could not check processing status."}
        </Typography>}
        {data?.runs.map(run => {
          const state = run.status === "pause_requested" ? "Pausing" :
            run.status === "cancel_requested" ? "Cancelling" : undefined;
          const stage = [run.stage, run.file, run.embedding && "Building embeddings"].filter(Boolean).join(" · ");
          return <Box key={run.run_id} sx={{ borderTop: 1, borderColor: "divider", pt: 0.75, minWidth: 0 }}>
            <MuiLink component={Link} to={buildRunRoute(run.run_id)} variant="body2"
              onClick={() => setAnchor(null)} sx={{ display: "block" }} noWrap>
              {run.title}
            </MuiLink>
            {(state || stage) && <Typography variant="caption" component="div"
              color="text.secondary" noWrap title={[state, stage].filter(Boolean).join(" · ")}>
              {[state, stage].filter(Boolean).join(" · ")}
            </Typography>}
            {run.total != null && run.total > 1 && run.completed != null && <Typography variant="caption" color="text.secondary">
              {run.completed} of {run.total} handled
            </Typography>}
          </Box>;
        })}
      </Stack>
    </Popover>
  </>;
}
