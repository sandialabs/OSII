import { ProgressiveList } from "../../../components/MoreRows";
import { ToolTitle } from "../../../components/workbench/ToolWorkspace";
import { searchLabel } from "../../../domain/searchLabels";
import { WorkHistory, useSaveWork } from "../../../components/discovery/WorkHistory";
import { libraryId } from "../../../api/librarySession";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  Alert,
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  CircularProgress,
  Stack,
  TextField,
  Tooltip,
  Typography,
} from "@mui/material";
import SearchOutlinedIcon from "@mui/icons-material/SearchOutlined";
import HistoryOutlinedIcon from "@mui/icons-material/HistoryOutlined";
import LocalOfferOutlinedIcon from "@mui/icons-material/LocalOfferOutlined";
import TuneOutlinedIcon from "@mui/icons-material/TuneOutlined";
import { createSearchParams, Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";

import type { ScopeDescribeRequest, SearchMode, SearchScopedResponse } from "../../../api/types";
import { ScopePicker } from "../../../components/discovery/ScopePicker";
import { AskSources } from "../../../components/discovery/AskSources";
import { scopeKey } from "../../../components/discovery/sources";
import { useSearch } from "../../../hooks/useSearch";
import { buildFileRoute } from "../../../utils/routes";
import { toSearchResultModel, type SearchResultModel } from "../../../domain/search";
import { SearchResultCard } from "../components/SearchResultCard";
import { RecentActivity } from "../../../components/discovery/RecentActivity";
import { KeywordExplorer, ScopeSuggestions } from "../../../components/discovery/ScopeSuggestions";
import { useActivityHistory } from "../../../hooks/useActivityHistory";
import type { ActivityHistoryEntry } from "../../../utils/activityHistory";

import { SearchModeSelect } from "../components/SearchModeSelect";

function coerceMode(value: string | null): SearchMode {
  if (value === "semantic" || value === "lexical" || value === "hybrid") {
    return value;
  }
  return "hybrid";
}

type SavedSearch = { scope: ScopeDescribeRequest } & (
  { failed?: false; response: SearchScopedResponse } |
  { failed: true; response: Pick<SearchScopedResponse, "query" | "mode"> }
);

export function SearchPage() {
  const saved = useSaveWork<SavedSearch>("search");
  const written = useRef("");
  const location = useLocation();
  const [snapshot, setSnapshot] = useState<{ id: string; entry: SavedSearch; fresh?: boolean; error?: string }>();
  const savedId: string | undefined = location.state?.savedSearch;
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const recentSearches = useActivityHistory("search");

  const initialQuery = searchParams.get("q") ?? "";
  const initialMode = coerceMode(searchParams.get("mode"));
  const submitted = useMemo<ScopeDescribeRequest>(() => {
    switch (searchParams.get("scope_type")) {
      case "collection": return { scope_type: "collection", collection_id: searchParams.get("collection_id") ?? "" };
      case "folder": return { scope_type: "folder", folder_id: searchParams.get("folder_id") ?? "" };
      case "object": return { scope_type: "object", file_id: searchParams.get("file_id") ?? "" };
      default: return { scope_type: "root" };
    }
  }, [searchParams]);

  const [queryInput, setQueryInput] = useState(initialQuery);
  const [mode, setMode] = useState<SearchMode>(initialMode);
  const [effectiveScope, setScope] = useState(submitted);
  const [panel, setPanel] = useState<"options" | "keywords" | "history" | null>(null);

  useEffect(() => {
    setQueryInput(initialQuery);
    setMode(initialMode);
    setScope(submitted);
  }, [initialQuery, initialMode, submitted]);

  const query = initialQuery;
  const hasSearched = Boolean(query.trim());
  useEffect(() => {
    if (!hasSearched && !savedId) setSnapshot(undefined);
  }, [hasSearched, savedId]);
  const scopeSelected = Boolean(scopeKey(effectiveScope).id);

  const current = snapshot && snapshot.id === savedId ? snapshot.entry : undefined;
  const showingSaved = current && !snapshot?.fresh;
  const { data: live, isLoading, isError, error, isFetching } = useSearch({
    query, mode: initialMode, scope: submitted, topK: 12, attempt: location.key,
    enabled: hasSearched && !!scopeKey(submitted).id && !savedId && !searchParams.has("saved"),
  });
  const data = current ? current.failed ? undefined : current.response : live;
  useEffect(() => {
    if (!libraryId() || savedId || !query || isFetching || (!live && !isError) || written.current === location.key) return;
    // Record a submission once. Back and reload reopen the snapshot. A
    // deliberate repeat of the same terms gets its own history entry.
    written.current = location.key;
    const entry: SavedSearch = live && !isError ? { response: live, scope: submitted }
      : { failed: true, response: { query, mode: initialMode }, scope: submitted };
    const id = crypto.randomUUID();
    saved.save(id, query, entry);
    setSnapshot({ id, entry, fresh: true, error: error?.message });
    navigate(location.pathname + location.search, { replace: true, state: { savedSearch: id } });
  }, [live, query, isError, isFetching, savedId, submitted, location.key]);

  const results = useMemo(
    () => (data?.results ?? []).map(toSearchResultModel),
    [data?.results],
  );
  const resultFileIds = [...new Set(results.map(result => result.fileId))];

  const runSearch = (
    text: string,
    nextMode: SearchMode,
    nextScope: ScopeDescribeRequest,
    previous?: { id: string; entry: SavedSearch },
  ) => {
    const cleanText = text.trim();
    if (!cleanText) return;
    setSnapshot(previous);
    const next = new URLSearchParams();
    next.set("q", cleanText);
    next.set("mode", nextMode);
    next.set("scope_type", nextScope.scope_type);
    setQueryInput(cleanText);
    setMode(nextMode);
    if (nextScope.scope_type === "collection") next.set("collection_id", nextScope.collection_id);
    if (nextScope.scope_type === "object") next.set("file_id", nextScope.file_id);
    if (nextScope.scope_type === "folder") next.set("folder_id", nextScope.folder_id);
    setScope(nextScope);
    setPanel(null);
    if (!libraryId()) recentSearches.add({ text: cleanText, scope: nextScope, mode: nextMode });
    navigate(`/search?${next.toString()}`, { state: previous ? { savedSearch: previous.id } : null,
      replace: (!!previous && previous.id === savedId) || searchParams.has("saved") });
  };

  const restore = (entry: SavedSearch, id: string) =>
    runSearch(entry.response.query, entry.response.mode, entry.scope, { id, entry });
  const removed = (id: string) => {
    // The router can defer navigation. Clearing the snapshot first would
    // trigger a restore of the deleted ID while the old route is still active.
    if (savedId === id) navigate("/search", { replace: true });
  };
  const handleSearch = () => runSearch(queryInput, mode, effectiveScope);

  const handleRecentSearch = (entry: ActivityHistoryEntry) => {
    runSearch(entry.text, entry.mode ?? "semantic", entry.scope);
  };

  const handleOpen = (result: SearchResultModel) => {
    navigate(
      buildFileRoute({
        fileId: result.fileId,
        charStart: result.charStart,
        charEnd: result.charEnd,
        page: result.page,
        segmentId: result.segmentId,
      }),
      { state: { searchPhrase: query } },
    );
  };

  return (
    <Stack spacing={1.5}>
      <Box component="form" role="search" onSubmit={event => {
        event.preventDefault();
        if (scopeSelected) handleSearch();
      }}>
        <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap">
          <ToolTitle title="Search" icon="search" help="Find passages in a file, folder, collection or library. Choose a search method in Options. Save selected results to a collection when you want to keep them together." />
          <ScopePicker label="Search in" value={effectiveScope} onChange={next => {
            setScope(next);
            if (query) runSearch(query, initialMode, next);
          }} />
          <Stack direction="row" gap={0.75} alignItems="center" flexWrap="wrap" sx={{ minWidth: 0, flex: "1 1 450px" }}>
            <TextField sx={{ flex: "1 1 160px", minWidth: 0 }} size="small" label="Search files" value={queryInput}
              onChange={event => setQueryInput(event.target.value)} />
            <Button type="submit" variant="contained" disabled={!queryInput.trim() || !scopeSelected}
              aria-label="Search" sx={{ minWidth: 40, px: 1.25 }}>
              <SearchOutlinedIcon fontSize="small" />
            </Button>
            <Tooltip title="Search options">
              <Button size="small" color="secondary" aria-label="Search options" onClick={() => setPanel("options")}
                sx={{ minWidth: 32, gap: 0.75, textTransform: "none" }}>
                <TuneOutlinedIcon fontSize="small" /><Box component="span" display={{ xs: "none", sm: "inline" }}>Options</Box>
              </Button>
            </Tooltip>
            <Tooltip title="Explore by keyword">
              <IconButton size="small" aria-label="Explore by keyword" onClick={() => setPanel("keywords")}><LocalOfferOutlinedIcon fontSize="small" /></IconButton>
            </Tooltip>
            <WorkHistory<SavedSearch> kind="search" restore={restore} onRemove={removed}
              restoreId={!current ? savedId : undefined} settle={saved.settle} />
            {!libraryId() && recentSearches.entries.length > 0 && <Tooltip title="Recent searches">
              <IconButton size="small" aria-label="Earlier search prompts" onClick={() => setPanel("history")}><HistoryOutlinedIcon fontSize="small" /></IconButton>
            </Tooltip>}
          </Stack>
        </Stack>
      </Box>
      {saved.error && <Alert severity="warning">{saved.error}</Alert>}
      {(showingSaved || current?.failed) && <Alert severity={current?.failed ? "error" : "info"} action={<Button onClick={() => runSearch(query, initialMode, submitted)}>Run again</Button>}>
        {current?.failed ? "Search failed. " + (snapshot?.error ?? "Edit the query or try again.") : "Saved results"}
      </Alert>}
      {!hasSearched && <>
        <WorkHistory<SavedSearch> cards kind="search" restore={restore} />
        <ScopeSuggestions scope={effectiveScope} tool="search" onSelect={value => runSearch(value, mode, effectiveScope)} />
      </>}

      <Dialog open={panel !== null} onClose={() => setPanel(null)} fullWidth maxWidth="sm" aria-labelledby="search-panel-title">
        {panel === "options" && <DialogTitle id="search-panel-title">Search options</DialogTitle>}
        <DialogContent>
          {panel === "options" && <Stack spacing={1.5} sx={{ pt: 0.5 }}>
            <SearchModeSelect value={mode} onChange={setMode} />
          </Stack>}
          {panel === "keywords" && <KeywordExplorer scope={effectiveScope} titleId="search-panel-title"
            onSelect={word => runSearch(word, "hybrid", effectiveScope)} />}
          {panel === "history" && <RecentActivity entries={recentSearches.entries} onSelect={handleRecentSearch} titleId="search-panel-title"
            onDelete={recentSearches.remove} onClear={recentSearches.clear} />}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setPanel(null)}>Close</Button>
          {panel === "options" && <Button variant="contained" disabled={!scopeSelected}
            onClick={() => queryInput.trim() ? handleSearch() : setPanel(null)}>{queryInput.trim() ? "Search" : "Done"}</Button>}
        </DialogActions>
      </Dialog>

      {hasSearched && !isLoading && !isError && data && (
        <Stack spacing={0.25}>
          <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center" justifyContent="space-between">
            <Typography component="h2" variant="body2" color="text.secondary">
              {results.length} {results.length === 1 ? "match" : "matches"} for “{query}”
            </Typography>
            {resultFileIds.length > 0 && <AskSources label="Ask about these results" fileIds={resultFileIds} />}
            {resultFileIds.length > 0 && (
              <Button
                component={Link}
                to={{ pathname: "/tools/collections", search: createSearchParams({ file_id: resultFileIds }).toString() }}
                size="small"
              >
                Open in Collection Builder
              </Button>
            )}
          </Stack>
          {data.retrieval_mode_used !== data.mode && <Typography variant="caption" color="warning.main">
            Requested {searchLabel(data.mode)}. Showing results from {searchLabel(data.retrieval_mode_used)}.
          </Typography>}
        </Stack>
      )}

      {isLoading && !savedId ? (
        <Stack direction="row" spacing={2} alignItems="center">
          <CircularProgress size={24} />
          <Typography>Searching…</Typography>
        </Stack>
      ) : isError && !savedId ? (
        <Alert severity="error">
          Search failed.
          {error instanceof Error ? ` ${error.message}` : ""}
        </Alert>
      ) : !hasSearched || results.length === 0 ? null : (
        <Stack spacing={1.25}>
          <ProgressiveList key={query} items={results} render={(result) => (
            <SearchResultCard
              key={`${result.fileId}:${result.charStart ?? "none"}:${result.charEnd ?? "none"}`}
              result={result}
              onOpen={handleOpen}
            />
          )} />
        </Stack>
      )}
    </Stack>
  );
}
