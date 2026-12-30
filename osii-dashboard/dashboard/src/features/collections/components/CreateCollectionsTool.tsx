import { ToolHistory } from "../../../components/discovery/ToolHistory";
import { MoreRows } from "../../../components/MoreRows";
import { AskSources } from "../../../components/discovery/AskSources";
import { ToolTitle } from "../../../components/workbench/ToolWorkspace";
import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import {
  Alert,
  Autocomplete,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  InputAdornment,
  LinearProgress,
  List,
  ListItemButton,
  ListItemText,
  MenuItem,
  Stack,
  Tab,
  Tabs,
  TextField,
  Typography,
} from "@mui/material";
import SearchOutlined from "@mui/icons-material/SearchOutlined";
import { CollectionSuggestions } from "./CollectionSuggestions";
import { apiJson } from "../../../api/client";
import { useWorkbenchHome } from "../../../hooks/useWorkbenchHome";
import {
  folderGroups,
  matchingCandidates,
  type CollectionCandidate,
} from "../collectionBuilder";

/** Shared selection/review UI. Product adapters own collection writes. */
export function CreateCollectionsTool({
  create,
}: {
  create: (name: string, ids: string[], description?: string) => Promise<void>;
}) {
  const home=useWorkbenchHome();
  const [params] = useSearchParams(),
    client = useQueryClient();
  const [mode, setMode] = useState(() => params.get("source") === "suggestions" ? "suggestions" : "files"),
    [query, setQuery] = useState(""),
    [name, setName] = useState("");
  const [selected, setSelected] = useState<Set<string>>(
    () => new Set(params.getAll("file_id").filter(Boolean)),
  );
  const [selectedOnly, setSelectedOnly] = useState(() => params.has("file_id"));
  const [target, setTarget] = useState("");
  const existing = useQuery({
    queryKey: ["collections", "builder"],
    queryFn: () =>
      apiJson<{
        items?: { id: string; name: string; can_manage?: boolean }[];
        collections?: { id: string; name: string; updated_utc: string }[];
      }>("/api/collections"),
  });
  const choices = (
    existing.data?.items ||
    existing.data?.collections ||
    []
  ).filter((item) => !("can_manage" in item) || item.can_manage);
  const [folders, setFolders] = useState<string[]>([]),
    [separate, setSeparate] = useState(true);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [saved, setSaved] = useState<Set<string>>(new Set());
  const [folderLimit, setFolderLimit] = useState(50);
  const [reviewOpen, setReviewOpen] = useState(false),
    [limit, setLimit] = useState(40);
  const catalog = useQuery({
    queryKey: ["collection-candidates"],
    queryFn: async ({ signal }) => {
      const documents: CollectionCandidate[] = [];
      let cursor: string | null = null;
      const seen = new Set<string>();
      do {
        const result: {
          items: CollectionCandidate[];
          next_cursor: string | null;
        } = await apiJson<{
          items: CollectionCandidate[];
          next_cursor: string | null;
        }>(
          `/api/catalog/files?limit=500${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`,
          { signal },
        );
        documents.push(...result.items);
        cursor = result.next_cursor;
        if (cursor && seen.has(cursor))
          throw Error(
            "File catalog repeated a page. Retry before creating collections.",
          );
        if (cursor) seen.add(cursor);
      } while (cursor);
      return [...new Map(documents.map((doc) => [doc.file_id, doc])).values()];
    },
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    staleTime: 30_000,
  });
  const documents = catalog.data || [],
    allowed = useMemo(
      () => new Set(documents.map((doc) => doc.file_id)),
      [documents],
    );
  const groups = useMemo(() => folderGroups(documents), [documents]),
    matches = useMemo(
      () => matchingCandidates(documents, query),
      [documents, query],
    );
  const visibleMatches = selectedOnly ? matches.filter((doc) => selected.has(doc.file_id)) : matches;
  useEffect(() => {
    setError("");
  }, [mode, selected, folders, name, separate, target]);
  const ids =
    mode === "folders"
      ? groups
          .filter((group) => folders.includes(group.path))
          .flatMap((group) => group.documents.map((doc) => doc.file_id))
      : [...selected].filter((id) => allowed.has(id));
  const proposals =
    mode === "folders" && separate && !target
      ? groups
          .filter((group) => folders.includes(group.path))
          .map((group) => ({
            name: `${name.trim() ? name.trim() + " · " : ""}${group.label}`,
            ids: group.documents.map((doc) => doc.file_id),
          }))
      : [
          {
            name: target
              ? choices.find((item) => item.id === target)?.name || ""
              : name.trim(),
            ids,
          },
        ];
  const valid =
    proposals.length > 0 &&
    proposals.every(
      (proposal) =>
        proposal.name &&
        proposal.name.length <= 150 &&
        proposal.ids.length > 0 &&
        proposal.ids.length <= 10000,
    );
  const key = (proposal: (typeof proposals)[number]) =>
    JSON.stringify([target, proposal]);
  const remaining = proposals.filter((proposal) => !saved.has(key(proposal)));
  const canSave = valid && catalog.isSuccess && !busy && remaining.length > 0;
  const save = async () => {
    setReviewOpen(false);
    setBusy(true);
    setError("");
    try {
      for (const proposal of remaining) {
        if (target)
          await apiJson(
            `/api/collections/${encodeURIComponent(target)}/members`,
            { method: "POST", json: { file_ids: proposal.ids } },
          );
        else await create(proposal.name, proposal.ids);
        setSaved((previous) => new Set([...previous, key(proposal)]));
      }
      await client.invalidateQueries({ queryKey: ["collections"] });
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Stack spacing={1.5} sx={{ maxWidth: 1000, mx: "auto" }}>
      <Stack direction="row" gap={1} flexWrap="wrap" alignItems="center">
        <ToolTitle title="Collection Builder" icon="collections" help="Start from a suggestion, individual files, folders or related topics. Saving a collection groups the files without moving them." />
        <ToolHistory tool="collections" disabled={busy || existing.isPending} extra={() => (existing.data?.collections ?? [])
          .map(row => ({ id: row.id, title: row.name, updated: row.updated_utc, to: "/collections/" + encodeURIComponent(row.id) }))
          .sort((a, b) => b.updated.localeCompare(a.updated))} />
        <Button component={Link} sx={{ ml: "auto" }} to="/collections">
          View collections
        </Button>
      </Stack>
      <Tabs
        value={mode}
        onChange={(_, value) => setMode(value)}
        aria-label="Collection source"
      >
        <Tab value="suggestions" label="Suggested" disabled={busy}/>
        <Tab value="files" label="Select files" disabled={busy} />
        <Tab value="folders" label="Folders" disabled={busy} />
        <Tab value="topics" label="Topics" disabled={busy} />
      </Tabs>
      {catalog.isPending && (
        <LinearProgress aria-label="Loading all collection candidates" />
      )}
      {catalog.isError && (
        <Alert
          severity="error"
          action={<Button onClick={() => void catalog.refetch()}>Retry</Button>}
        >
          Could not load the complete file catalog.{" "}
          {(catalog.error as Error).message}
        </Alert>
      )}
      {mode === "suggestions" ? <CollectionSuggestions create={create}/> : mode === "topics" ? (
        <Stack spacing={2}>
          <Typography>
            Preview a cluster or draw around related documents, then save them
            as a collection.
          </Typography>
          <Button
            component={Link}
            to="/topics"
            disabled={home.data?.tools.topics?.enabled !== true}
            variant="contained"
            sx={{ alignSelf: "start" }}
          >
            Select a topic cluster
          </Button>
          {home.data?.tools.topics?.enabled !== true && <Typography variant="caption" color="text.secondary">{home.isError ? "Topic readiness unavailable. Retry from the Toolbox." : home.data?.tools.topics?.reason ?? "Checking topic readiness…"}</Typography>}
        </Stack>
      ) : (
        <>
          <Stack
            component="form"
            aria-label="Save collection"
            direction="row"
            spacing={1}
            useFlexGap
            flexWrap="wrap"
            alignItems="center"
            onSubmit={(event) => {
              event.preventDefault();
              if (!canSave) return;
              if (proposals.length > 1) setReviewOpen(true);
              else void save();
            }}
          >
            <TextField
              select
              label="Save to"
              value={target}
              disabled={busy}
              size="small"
              sx={{ flex: "1 1 160px" }}
              onChange={(event) => setTarget(event.target.value)}
            >
              <MenuItem value="">New collection</MenuItem>
              {choices.map((item) => (
                <MenuItem key={item.id} value={item.id}>
                  {item.name}
                </MenuItem>
              ))}
            </TextField>
            {!target && (
              <TextField
                label={mode === "folders" && separate ? "Optional name prefix" : "Collection name"}
                value={name}
                size="small"
                disabled={busy}
                sx={{ flex: "2 1 180px" }}
                onChange={(event) => setName(event.target.value)}
                inputProps={{ maxLength: 150 }}
              />
            )}
            {mode === "folders" && (
              <Typography variant="body2" color="text.secondary">{ids.length} selected</Typography>
            )}
            <Button variant="contained" type="submit" disabled={!canSave}>
              {busy ? "Saving…" : target ? "Add files" : proposals.length > 1 ? "Save collections" : "Save collection"}
            </Button>
          </Stack>
          {proposals.some((proposal) => proposal.ids.length > 10000) && (
            <Alert severity="warning">A collection supports up to 10,000 files. Save a smaller selection.</Alert>
          )}
          {error && (
            <Alert severity="error">
              {error} Completed changes are kept. Retry to save the rest.
            </Alert>
          )}
          {valid && !remaining.length && !error && (
            <Alert severity="success">
              {target ? "Documents added to the collection." : proposals.length === 1 ? "Collection saved." : "Collections saved."}
            </Alert>
          )}
          {mode === "folders" ? (
            <Stack spacing={1}>
              <Autocomplete
                multiple
                options={groups}
                onInputChange={() => setFolderLimit(50)}
                ListboxProps={{ onScroll: ({ currentTarget: list }) => {
                  if (folderLimit < groups.length && list.scrollHeight - list.scrollTop - list.clientHeight < 160)
                    setFolderLimit(folderLimit + 50);
                } }}
                value={groups.filter((group) => folders.includes(group.path))}
                onChange={(_, value) =>
                  setFolders(value.map((group) => group.path))
                }
                getOptionLabel={(group) =>
                  `${group.label} · ${group.documents.length} files`
                }
                isOptionEqualToValue={(a, b) => a.path === b.path}
                filterOptions={(options, state) =>
                  options
                    .filter((option) =>
                      option.label
                        .toLocaleLowerCase()
                        .includes(state.inputValue.toLocaleLowerCase()),
                    )
                    .slice(0, folderLimit)
                }
                disabled={busy || !catalog.isSuccess}
                renderInput={(input) => (
                  <TextField
                    {...input}
                    label="Folders (files directly inside)"
                  />
                )}
              />
              <FormControlLabel
                control={
                  <Checkbox
                    checked={separate}
                    disabled={busy}
                    onChange={(_, value) => setSeparate(value)}
                  />
                }
                label="Create one collection per selected folder"
                disabled={Boolean(target)}
              />
            </Stack>
          ) : (
            <>
              <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
                <TextField
                  label={selectedOnly ? "Filter selected files" : "Filter names or paths"}
                  size="small"
                  value={query}
                  disabled={busy}
                  sx={{ flex: "1 1 190px" }}
                  InputProps={{ startAdornment: <InputAdornment position="start"><SearchOutlined fontSize="small" /></InputAdornment> }}
                  onChange={(event) => {
                    setQuery(event.target.value);
                    setLimit(40);
                  }}
                />
                <Typography variant="body2" color="text.secondary" aria-live="polite">
                  {ids.length} selected · {visibleMatches.length} matching
                </Typography>
                {ids.length > 0 && <AskSources label="Ask about selected files" fileIds={ids} />}
                <Button size="small" disabled={busy || (!selectedOnly && !ids.length)} onClick={() => {
                  setSelectedOnly(!selectedOnly);
                  setLimit(40);
                }}>
                  {selectedOnly ? "Show all files" : "Show selected"}
                </Button>
                {!selectedOnly && (
                <Button
                  size="small"
                  disabled={busy || !catalog.isSuccess || !matches.length}
                  onClick={() =>
                    setSelected(
                      (current) =>
                        new Set([
                          ...current,
                          ...matches.map((doc) => doc.file_id),
                        ]),
                    )
                  }
                >
                  Select matching
                </Button>
                )}
                <Button size="small" disabled={busy || !ids.length} onClick={() => setSelected(new Set())}>
                  Clear
                </Button>
              </Stack>
              <List
                dense
                aria-label="Collection file selector"
                sx={{
                  maxHeight: 360,
                  overflow: "auto",
                  border: 1,
                  borderColor: "divider",
                  borderRadius: 1,
                }}
              >
                {visibleMatches.slice(0, limit).map((doc) => (
                  <ListItemButton
                    key={doc.file_id}
                    disabled={busy}
                    role="checkbox"
                    aria-checked={selected.has(doc.file_id)}
                    onClick={() =>
                      setSelected((current) => {
                        const next = new Set(current);
                        if (next.has(doc.file_id)) next.delete(doc.file_id);
                        else next.add(doc.file_id);
                        return next;
                      })
                    }
                    sx={{ py: 0, px: 1, minHeight: 36 }}
                  >
                    <Checkbox
                      checked={selected.has(doc.file_id)}
                      tabIndex={-1}
                      disableRipple
                      inputProps={{ "aria-hidden": true }}
                      size="small"
                      sx={{ p: 0.5, mr: 0.75 }}
                    />
                    <ListItemText
                      primary={doc.filename}
                      secondary={doc.source_relpath}
                      primaryTypographyProps={{ noWrap: true }}
                      secondaryTypographyProps={{ noWrap: true }}
                      sx={{ my: 0.25 }}
                    />
                  </ListItemButton>
                ))}
              {limit < visibleMatches.length && <li><MoreRows cursor={limit} load={() => setLimit(limit + 40)}>Show more matching files</MoreRows></li>}
              </List>
              {catalog.isSuccess && !!documents.length && !visibleMatches.length && (
                <Typography variant="body2" color="text.secondary">
                  {selectedOnly && !ids.length ? "No selected files." : "No matching files."}
                </Typography>
              )}
            </>
          )}
          {catalog.isSuccess && !documents.length && (
            <Alert severity="info">
              Add documents before creating a collection.
            </Alert>
          )}
          <Dialog open={reviewOpen} onClose={() => setReviewOpen(false)} aria-labelledby="review-collections-title" fullWidth maxWidth="sm">
            <DialogTitle id="review-collections-title">Review collections</DialogTitle>
            <DialogContent dividers>
              <Stack spacing={0.5}>
                {proposals.map((proposal, index) => (
                  <Typography key={index} variant="body2">
                    {proposal.name} · {proposal.ids.length} files
                    {saved.has(key(proposal)) ? " · Saved" : ""}
                  </Typography>
                ))}
              </Stack>
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setReviewOpen(false)}>Cancel</Button>
              <Button variant="contained" disabled={!canSave} onClick={() => void save()}>
                Save {remaining.length} {remaining.length === 1 ? "collection" : "collections"}
              </Button>
            </DialogActions>
          </Dialog>
        </>
      )}
    </Stack>
  );
}
