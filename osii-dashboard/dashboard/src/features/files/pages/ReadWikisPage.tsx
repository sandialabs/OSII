import { RecentItems, ToolHistory, useRecentView } from "../../../components/discovery/ToolHistory";
import { ProgressiveList } from "../../../components/MoreRows";
import { ToolTitle } from "../../../components/workbench/ToolWorkspace";
import { Alert, Button, LinearProgress, List, ListItemButton, ListItemText, Paper, Stack, Typography } from "@mui/material";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { listEnrichments } from "../../../api/enrichments";
import { scopeKey } from "../../../components/discovery/sources";
import type { EnrichmentListEntryFile, ScopeDescribeRequest } from "../../../api/types";
import { ScopePicker } from "../../../components/discovery/ScopePicker";
import { buildWikiRoute, CREATE_WIKI_PATH, READ_WIKIS_PATH, wikiRouteScope } from "../../../utils/routes";
import { WikiProductEditor } from "../components/WikiProductEditor";

export function ScopeWikis({ scope, search, listOnly }: { scope: ScopeDescribeRequest; search: URLSearchParams; listOnly?: boolean }) {
  const ready = scope.scope_type === "root" || Boolean(scope.scope_type === "object" ? scope.file_id
    : scope.scope_type === "folder" ? scope.folder_id : scope.collection_id);
  const list = useQuery({
    queryKey: ["enrichments", "scope", scope], queryFn: () => listEnrichments(scope), enabled: ready,
  });
  const wikis = (list.data?.enrichments ?? []).filter(
    (entry): entry is EnrichmentListEntryFile => entry.kind === "file" && entry.artifact_type === "wiki_markdown",
  );
  const filename = search.get("file");
  const method = search.get("method");
  const selected = filename ? wikis.find(wiki => wiki.name === filename)
    : wikis.find(wiki => wiki.name === `wiki--${method}.json`) ?? (wikis.length === 1 ? wikis[0] : undefined);
  const processor = selected?.name.match(/^wiki--(.+)\.json$/)?.[1];
  useRecentView("wiki", !listOnly && selected ? {
    title: selected.title || "Wiki", source: scopeKey(scope),
    to: buildWikiRoute(READ_WIKIS_PATH, scope, processor ? { method: processor } : { file: selected.name }),
  } : undefined);
  if (!ready) return null;
  if (list.isPending) return <LinearProgress aria-label="Loading saved wikis" />;
  if (list.isError) return <Alert severity="error" action={<Button onClick={() => void list.refetch()}>Retry</Button>}>Saved wikis could not be loaded.</Alert>;
  if (!wikis.length) return <Typography color="text.secondary">No saved wikis here.</Typography>;
  return <>
    {filename && !selected && <Alert severity="warning">This wiki is no longer available here.</Alert>}
    {(listOnly || !selected || wikis.length > 1) && <Paper variant="outlined"><List dense aria-label="Saved wikis">
      <ProgressiveList items={wikis} render={wiki => <ListItemButton key={wiki.name} component={Link} selected={wiki === selected}
        to={buildWikiRoute(READ_WIKIS_PATH, scope, { file: wiki.name })}>
        <ListItemText primary={wiki.title || wiki.name} />
      </ListItemButton>} />
    </List></Paper>}
    {!listOnly && selected && <WikiProductEditor scope={scope} filename={selected.name} />}
  </>;
}

export function ReadWikisPage() {
  const [search] = useSearchParams();
  const navigate = useNavigate();
  const scope = wikiRouteScope(search);
  return <Stack spacing={1.5} sx={{ maxWidth: 960 }}>
    <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1}>
      <ToolTitle title="Wikis" icon="wiki" help="Open a recent wiki or choose where to look. Edits are saved as new versions of that wiki." />
      <ScopePicker value={scope ?? { scope_type: "collection", collection_id: "" }}
        onChange={next => navigate(buildWikiRoute(READ_WIKIS_PATH, next))} />
      <ToolHistory tool="wiki" />
      <Stack direction="row" sx={{ ml: "auto" }} spacing={1}>
        {scope && <Button component={Link} to={READ_WIKIS_PATH}>Recent wikis</Button>}
        <Button component={Link} to={buildWikiRoute(CREATE_WIKI_PATH, scope)} variant="outlined">Create a wiki</Button>
      </Stack>
    </Stack>
    {scope ? <ScopeWikis scope={scope} search={search} /> : <Paper variant="outlined" sx={{ p: 1 }}>
      <Typography component="h2" variant="subtitle1" fontWeight={700} sx={{ px: 2 }}>Recent wikis</Typography>
      <RecentItems tool="wiki" />
    </Paper>}
  </Stack>;
}
