import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import HelpOutlineIcon from "@mui/icons-material/HelpOutline";
import ArrowDownwardIcon from "@mui/icons-material/ArrowDownward";
import { Alert, Box, Button, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, MenuItem, Paper, Stack, TextField, Tooltip, Typography } from "@mui/material";
import { getRagStrategySource } from "../../../api/chat";
import type { RagStrategyGuide as Guide, RagProfiles } from "../types";

export function RagStrategyGuide({ catalog, selected }: { catalog: RagProfiles; selected: string }) {
  const [guideId, setGuideId] = useState<string | null>(null);
  const [sourceId, setSourceId] = useState<string | null>(null);
  const guides = catalog.guides ?? [];
  const guide = guides.find(item => item.id === guideId);
  const unavailable = catalog.profiles.find(item => item.id === guideId)?.unavailable_reason;

  return <>
    <Tooltip title="RAG strategy guide">
      <IconButton aria-label="RAG strategy guide" disabled={!guides.length}
        onClick={() => { setSourceId(null); setGuideId(selected); }}><HelpOutlineIcon /></IconButton>
    </Tooltip>
    <Dialog open={guideId !== null} onClose={() => setGuideId(null)} fullWidth maxWidth="md"
      aria-labelledby="rag-guide-title">
      <DialogTitle id="rag-guide-title">RAG strategy guide</DialogTitle>
      <DialogContent dividers>
        {guide && <Stack spacing={2}>
          <TextField select size="small" label="Explain strategy" value={guideId}
            onChange={event => { setGuideId(event.target.value); setSourceId(null); }}>
            {guides.map(item => <MenuItem key={item.id} value={item.id}>{item.name}</MenuItem>)}
          </TextField>
          {unavailable && <Alert severity="info">{unavailable}</Alert>}
          <Stack direction={{ xs: "column", md: "row" }} gap={3}>
            <Stack flex={1} spacing={0.5} component="ol" aria-label="Strategy flow" sx={{ listStyle: "none", m: 0, p: 0 }}>
              {guide.steps.map((step, index) => <Box component="li" key={step.label}>
                {index > 0 && <ArrowDownwardIcon fontSize="small" aria-hidden sx={{ display: "block", mx: "auto", color: "text.secondary", mb: 0.5 }} />}
                <Paper variant="outlined" sx={{ p: 1.25 }}>
                  <Typography variant="subtitle2">{step.label}</Typography>
                  <Typography variant="body2" color="text.secondary">{step.detail}</Typography>
                </Paper>
              </Box>)}
            </Stack>
            <Stack flex={1} spacing={1}>
              <Typography variant="subtitle2">Python source</Typography>
              {guide.sources.map(file => <Button key={file.id} variant={sourceId === file.id ? "contained" : "outlined"}
                sx={{ alignSelf: "start", textTransform: "none" }} onClick={() => setSourceId(file.id)}>{file.label}</Button>)}
              <Typography variant="body2" color="text.secondary">Open a file at its relevant definition, or copy its path for your editor.</Typography>
            </Stack>
          </Stack>
          {sourceId && <StrategySource key={sourceId} id={sourceId} guide={guide} />}
        </Stack>}
      </DialogContent>
      <DialogActions><Button onClick={() => setGuideId(null)}>Close</Button></DialogActions>
    </Dialog>
  </>;
}

function StrategySource({ id, guide }: { id: string; guide: Guide }) {
  const source = useQuery({ queryKey: ["rag-strategy-source", id], queryFn: () => getRagStrategySource(id) });
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const viewer = useRef<HTMLDivElement>(null);
  const definition = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (source.data && viewer.current && definition.current) {
      viewer.current.scrollTop = Math.max(0, definition.current.offsetTop - 36);
      viewer.current.scrollIntoView({ block: "nearest" });
    }
  }, [source.data]);

  return <Stack spacing={1}>
    <Typography variant="body2" sx={{ fontFamily: "monospace", overflowWrap: "anywhere" }}>
      {source.data ? `${source.data.path}:${source.data.line}` : guide.sources.find(file => file.id === id)?.path}
    </Typography>
    {source.isPending && <CircularProgress size={18} aria-label="Loading strategy source" />}
    {source.error && <Alert severity="warning">{source.error.message}</Alert>}
    {source.data && <Button sx={{ alignSelf: "start" }} onClick={async () => {
      try {
        await navigator.clipboard.writeText(`${source.data.local_path}:${source.data.line}`);
        setCopied(true);
        setCopyFailed(false);
      } catch {
        setCopyFailed(true);
      }
    }}>{copied ? "Copied" : "Copy local path and line"}</Button>}
    {copyFailed && <Typography variant="body2" sx={{ overflowWrap: "anywhere" }}>
      {source.data?.local_path}:{source.data?.line}
    </Typography>}
    {source.data && <Box ref={viewer} component="pre" tabIndex={0} aria-label="Python source code"
      sx={{ position: "relative", maxHeight: 320, overflow: "auto", bgcolor: "action.hover", p: 1, m: 0, fontSize: 12 }}>
      {source.data.source.split("\n").map((line, index) => <Box component="span" key={index}
        ref={index + 1 === source.data.line ? definition : undefined}
        sx={{ display: "block", width: "max-content", minWidth: "100%", bgcolor: index + 1 === source.data.line ? "action.selected" : undefined }}>
        <Box component="span" aria-hidden sx={{ color: "text.secondary", userSelect: "none", mr: 2 }}>{String(index + 1).padStart(4)}</Box>{line}
      </Box>)}
    </Box>}
  </Stack>;
}
