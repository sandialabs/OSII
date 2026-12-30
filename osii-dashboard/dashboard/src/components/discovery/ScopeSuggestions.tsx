import SearchOutlinedIcon from "@mui/icons-material/SearchOutlined";
import { Alert, Box, Button, Chip, CircularProgress, Paper, Stack, Typography } from "@mui/material";

import type { ScopeDescribeRequest } from "../../api/types";
import { useEnrichmentJob } from "../../hooks/useEnrichmentJob";
import { useScopeKeywordSuggestions } from "../../hooks/useScopeKeywordSuggestions";

type Props = { scope: ScopeDescribeRequest; onSelect: (value: string) => void };
type Tool = "chat" | "report" | "search";

// Starters describe a task. A normalized keyword may never occur in the source.
function starters(tool: Tool, scope: ScopeDescribeRequest) {
  const single = scope.scope_type === "object";
  if (tool === "search") return {
    title: "Example searches",
    items: ["Dates and deadlines", "Costs and funding", "Decisions and recommendations"],
  };
  if (tool === "report") return {
    title: "Report ideas",
    items: [
      "Write a one-page brief with the main findings and supporting evidence.",
      "Build a timeline of key events. Cite a source for each date.",
      single ? "Separate the document’s conclusions from its open questions."
        : "Compare where the sources agree, where they differ, and what remains unclear.",
    ],
  };
  const label = { root: "library", collection: "collection", folder: "folder", object: "file" }[scope.scope_type];
  return {
    title: "Suggested questions",
    items: single ? [
      "What is this file about?",
      "Which passages support the main points?",
      "What questions does the author leave open?",
    ] : [
      `What are the main themes in this ${label}?`,
      "What changed over time? Give dated examples.",
      "Where do the sources disagree?",
    ],
  };
}

export function ScopeSuggestions({ tool, scope, onSelect }: Props & { tool: Tool }) {
  const { title, items } = starters(tool, scope);
  return <Paper variant="outlined" sx={{ p: 1.25 }}>
    <Typography variant="subtitle2" fontWeight={700} mb={1}>{title}</Typography>
    <Box sx={{ display: "grid", gap: 0.75, gridTemplateColumns: { xs: "1fr", md: "repeat(3, minmax(0, 1fr))" } }}>
      {items.map(value => <Chip key={value} label={value} variant="outlined" onClick={() => onSelect(value)}
        sx={{ height: "auto", borderRadius: 1.5, justifyContent: "start", textAlign: "left",
          "&:hover": { borderColor: "primary.dark" },
          "& .MuiChip-label": { whiteSpace: "normal", py: 1.2, fontSize: "0.9rem", lineHeight: 1.45 } }} />)}
    </Box>
  </Paper>;
}

export function KeywordExplorer({ scope, titleId, onSelect }: Props & { titleId: string }) {
  const suggestions = useScopeKeywordSuggestions(scope);
  const enrichment = useEnrichmentJob();
  const generate = () => enrichment.mutate({
    enricher_name: "noun_adjective_ngrams",
    scope,
    enricher_config: { top_k: 20 },
  });

  return <Stack spacing={1.25}>
    <Stack direction="row" justifyContent="space-between" alignItems="center" gap={1} flexWrap="wrap">
      <Typography id={titleId} variant="subtitle2" fontWeight={700}>Explore by keyword</Typography>
      {!suggestions.hasSnapshot && !suggestions.isLoading && !suggestions.isError &&
        <Button size="small" variant="outlined" onClick={generate} disabled={enrichment.isPending}>
          {enrichment.isPending ? "Starting…" : "Generate keyword snapshot"}
        </Button>}
    </Stack>
    {suggestions.isLoading && <CircularProgress size={18} />}
    {suggestions.keywords.length > 0 ? <>
      <Typography variant="caption" color="text.secondary">
        {suggestions.fromBatches ? "Examples from text batches. " : ""}Search terms may differ from the original wording.
      </Typography>
      <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap>
        {suggestions.keywords.map(value => <Chip key={value} icon={<SearchOutlinedIcon />} label={value}
          variant="outlined" onClick={() => onSelect(value)} />)}
      </Stack>
    </> : !suggestions.isLoading && !suggestions.isError && !enrichment.isSuccess &&
      <Typography variant="body2" color="text.secondary">No saved keywords for this source.</Typography>}
    {enrichment.isSuccess && !suggestions.hasSnapshot && <Alert severity="success">Generating keywords…</Alert>}
    {suggestions.isError && <Alert severity="warning">Saved keywords could not be loaded.</Alert>}
    {enrichment.isError && <Alert severity="error">{enrichment.error instanceof Error ? enrichment.error.message : "Could not start keyword generation."}</Alert>}
  </Stack>;
}
