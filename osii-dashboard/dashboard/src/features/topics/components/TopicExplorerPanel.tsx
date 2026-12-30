import { MoreRows } from "../../../components/MoreRows";
import { Component, useMemo, useState, type ReactNode } from "react";
import {
  Alert,
  ButtonBase,
  Dialog, DialogActions, DialogContent, DialogTitle, IconButton,
  ToggleButton, ToggleButtonGroup,
  Box,
  Button,
  Checkbox,
  MenuItem,
  Paper,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import { ArrowBack, OpenInNew } from "@mui/icons-material";
import { DocumentThumbnail } from "../../../resources/documents/components/DocumentThumbnail";
import type { TopicDocument, TopicMap, RelatedDocuments } from "../types";
import { topicViews } from "./views";
import { updateSelection, type SelectionMode } from "./geometry";
import { searchTopicDocuments, topicLabel } from "./presentation";

type CollectionChoice = { id: string; name: string };
export type TopicCollectionActions = {
  collections: CollectionChoice[];
  create: (name: string, ids: string[]) => Promise<void>;
  add: (id: string, ids: string[]) => Promise<void>;
  privateByDefault?: boolean;
};
export function TopicExplorerPanel({
  map,
  related,
  focusedId,
  onFocus,
  onOpen,
  collections,
  renderMetadata,
}: {
  map: TopicMap;
  related: RelatedDocuments | null | undefined;
  focusedId: string;
  onFocus: (id: string) => void;
  onOpen: (id: string) => void;
  collections: TopicCollectionActions;
  renderMetadata: (document: TopicDocument) => ReactNode;
}) {
  const [resetPreviewToken, setResetPreviewToken] = useState(0);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [preview, setPreview] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [viewId, setViewId] = useState(topicViews[0].id);
  const [reviewLimit, setReviewLimit] = useState(24);
  const [onlySelected, setOnlySelected] = useState(false);
  const [saveMode, setSaveMode] = useState<"new" | "existing" | null>(null);
  const [name, setName] = useState("");
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const allowed = useMemo(
    () => new Set(map.points.map((point) => point.file_id)),
    [map.points],
  );
  const relatedIds = useMemo(
    () => new Set(related?.results.map((document) => document.file_id) ?? []),
    [related],
  );
  const focused =
    map.points.find((point) => point.file_id === focusedId) ??
    (related?.document.file_id === focusedId ? related.document : undefined);
  const term = query.trim().toLocaleLowerCase();
  const matches = useMemo(
    () => searchTopicDocuments(map.points, query),
    [map.points, query],
  );
  const select = (ids: string[], mode: SelectionMode) => {
    setSelected((current) => updateSelection(current, ids, mode, allowed));
    setNotice("");
  };
  const review = useMemo(() => {
    const ids = preview.length ? new Set(preview) : selected;
    return map.points.filter((document) => ids.has(document.file_id));
  }, [map.points, preview, selected]);
  const View = (topicViews.find((view) => view.id === viewId) ?? topicViews[0])
    .View;
  const save = async (create: boolean) => {
    const ids = [...selected];
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (create) await collections.create(name.trim(), ids);
      else await collections.add(target, ids);
      const saved = new Set(ids);
      setSelected(
        (current) => new Set([...current].filter((id) => !saved.has(id))),
      );
      setPreview([]);
      setResetPreviewToken((value) => value + 1);
      setName("");
      setSaveMode(null);
      setOnlySelected(false);
      setNotice(`${ids.length} ${ids.length === 1 ? "file" : "files"} saved to the collection.`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const single = map.points.length === 1;
  const showDetail = focused && !preview.length && !onlySelected;
  const files = preview.length || onlySelected ? review : term.length >= 2 ? matches : map.points;
  const dismissPreview = () => {
    setPreview([]);
    setResetPreviewToken((value) => value + 1);
  };
  const inspect = (id: string) => {
    setOnlySelected(false);
    dismissPreview();
    onFocus(id);
  };
  return (
    <Box sx={{ minWidth: 0, containerType: "inline-size" }}>
      <Box sx={{
        display: "grid", gap: 1.5, alignItems: "start", gridTemplateColumns: "minmax(0, 1fr)",
        "@container (min-width: 840px)": {
          gridTemplateColumns: single ? "minmax(0, 680px)" : "minmax(0, 1fr) clamp(295px, 30%, 350px)",
        },
      }}>
        {single ? (
          <Alert severity="info" sx={{ gridColumn: 1 }}>
            Only one file is mapped. To compare files, choose a wider source or
            check the library’s search index.
          </Alert>
        ) : (
          <Paper variant="outlined" sx={{ p: 1.25, minWidth: 0 }}>
            {topicViews.length > 1 && (
              <TextField select size="small" label="Explorer view" value={viewId}
                onChange={(e) => setViewId(e.target.value)} sx={{ mb: 1 }}>
                {topicViews.map((view) => (
                  <MenuItem key={view.id} value={view.id}>{view.label}</MenuItem>
                ))}
              </TextField>
            )}
            <ExplorerViewBoundary key={viewId}>
              <View
                resetPreviewToken={resetPreviewToken}
                points={map.points}
                selectedId={focusedId}
                relatedIds={relatedIds}
                selectedIds={selected}
                onSelect={inspect}
                onSelection={(ids, mode) => {
                  select(ids, mode);
                  setOnlySelected(true);
                  setReviewLimit(24);
                }}
                onPreview={(ids) => {
                  setPreview(ids.filter((id) => allowed.has(id)));
                  setReviewLimit(24);
                }}
              />
            </ExplorerViewBoundary>
          </Paper>
        )}
        <Paper component="section" aria-label="Review mapped files" variant="outlined"
          sx={{
            minWidth: 0, overflow: "hidden", display: "flex", flexDirection: "column",
            "& button": { textTransform: "none" },
            "@container (min-width: 840px)": {
              maxHeight: single ? "none" : "clamp(380px, 61vh, calc(42cqw + 122px))",
            },
          }}>
          {preview.length > 0 ? (
            <Stack spacing={0.5} sx={{ p: 1 }}>
              <Typography variant="subtitle2">Preview · {preview.length} {preview.length === 1 ? "file" : "files"}</Typography>
              <Stack direction="row" gap={1} flexWrap="wrap">
                <Button size="small" variant="contained" onClick={() => {
                  select(preview, "add");
                  setOnlySelected(true);
                  dismissPreview();
                }}>{selected.size ? "Add to selection" : "Select group"}</Button>
                <Button color="secondary" size="small" onClick={dismissPreview}>Dismiss preview</Button>
              </Stack>
            </Stack>
          ) : (
            <Stack direction="row" gap={1} alignItems="center" justifyContent="space-between"
              sx={{ px: 1.25, py: 1, borderBottom: 1, borderColor: "divider" }}>
              {showDetail && !single ? (
                <Button size="small" color="secondary" startIcon={<ArrowBack fontSize="small" />}
                  onClick={() => onFocus("")}>Files</Button>
              ) : (
                <Typography component="h2" variant="subtitle2" fontWeight={700}>
                  {single ? "Mapped file" : onlySelected ? "Your selection" : "Mapped files"}
                </Typography>
              )}
              {!single && (
                <Button size="small" color="secondary" variant={onlySelected ? "contained" : "outlined"}
                  aria-pressed={onlySelected} onClick={() => {
                    if (onlySelected && focusedId) onFocus("");
                    setOnlySelected(!onlySelected);
                    setReviewLimit(24);
                  }}>
                  {onlySelected ? "All files" : `Selected (${selected.size})`}
                </Button>
              )}
            </Stack>
          )}
          {showDetail ? (
            <Stack gap={1} key={focused.file_id} sx={{ p: 1.5, minHeight: 0, overflowY: "auto", maxHeight: "55vh", "& > *": { flexShrink: 0 } }}>
              <Typography variant="subtitle1" fontWeight={700} lineHeight={1.35}>
                {topicLabel(focused, "titles")}
              </Typography>
              <Typography variant="caption" color="text.secondary">{focused.source_relpath}</Typography>
              <Stack direction="row" flexWrap="wrap" alignItems="center" gap={0.75}>
                <Button size="small" variant="contained" onClick={() => onOpen(focused.file_id)}>
                  Open document
                </Button>
                {allowed.has(focused.file_id) && (
                  <Button size="small" color="secondary" aria-pressed={selected.has(focused.file_id)}
                    onClick={() => select([focused.file_id], selected.has(focused.file_id) ? "remove" : "add")}>
                    {selected.has(focused.file_id) ? "Deselect" : "Select file"}
                  </Button>
                )}
              </Stack>
              <Box component="details">
                <Typography variant="body2" component="summary" sx={{ cursor: "pointer" }}>
                  Document metadata
                </Typography>
                <Box sx={{ pt: 1 }}>{renderMetadata(focused)}</Box>
              </Box>
              {related?.document.file_id === focusedId && related.results.length > 0 && (
                <>
                  <Typography variant="subtitle2" fontWeight={700}>Related files · similarity</Typography>
                  {related.results.map((document) => (
                    <Stack key={document.file_id} direction="row" gap={0.5} alignItems="center">
                      <Button size="small" color="secondary" onClick={() => inspect(document.file_id)}
                        sx={{ flex: 1, minWidth: 0, justifyContent: "start", textAlign: "left" }}>
                        {topicLabel(document, "titles")}
                      </Button>
                      <Typography variant="caption">{document.similarity.toFixed(3)}</Typography>
                      <IconButton size="small" aria-label={`Open ${document.filename}`}
                        onClick={() => onOpen(document.file_id)}><OpenInNew fontSize="small" /></IconButton>
                    </Stack>
                  ))}
                </>
              )}
            </Stack>
          ) : (
            <>
              {!preview.length && !onlySelected && !single && (
                <Stack gap={0.5} sx={{ p: 1 }}>
                  <TextField type="search" size="small" label="Search mapped documents"
                    placeholder="Title, filename, path or metadata" value={query}
                    onChange={(e) => { setQuery(e.target.value); setReviewLimit(24); }} />
                  {term.length === 1 && <Typography variant="caption">Type at least two characters.</Typography>}
                  {matches.length > 0 && (
                    <Button size="small" color="secondary" onClick={() => select(matches.map(d => d.file_id), "add")}>
                      Select all {matches.length} matches
                    </Button>
                  )}
                </Stack>
              )}
              <Box role="group" aria-label="Review cluster documents"
                key={preview.length ? "preview" : onlySelected ? "selection" : query}
                sx={{ minHeight: 0, overflowY: "auto", maxHeight: "45vh" }}>
                {!files.length && (
                  <Typography variant="body2" color="text.secondary" sx={{ p: 1.5 }}>
                    {onlySelected ? "No files selected. Check a file or circle a group on the map." : "No matching files."}
                  </Typography>
                )}
                {files.slice(0, reviewLimit).map((document) => (
                  <Stack key={document.file_id} direction="row" alignItems="center"
                    sx={{ borderTop: 1, borderColor: "divider", bgcolor: selected.has(document.file_id) ? "action.selected" : undefined }}>
                    <Checkbox size="small" inputProps={{ "aria-label": `Include ${document.filename}` }}
                      checked={selected.has(document.file_id)}
                      onChange={e => select([document.file_id], e.target.checked ? "add" : "remove")} />
                    {(onlySelected || preview.length > 0) && (
                      <Box sx={{ flexShrink: 0, "& > div": { width: 36, height: 48, overflow: "hidden" } }}>
                        <DocumentThumbnail fileId={document.file_id} filename={document.filename}
                          mime={document.media_type || (/\.pdf$/i.test(document.filename) ? "application/pdf" : "application/octet-stream")} />
                      </Box>
                    )}
                    <ButtonBase onClick={() => inspect(document.file_id)} title={document.source_relpath}
                      sx={{ py: 1, px: 0.75, flex: 1, minWidth: 0, textAlign: "left", display: "block",
                        "&:hover, &.Mui-focusVisible": { bgcolor: "action.hover" } }}>
                      <Typography component="span" variant="body2" display="block" fontWeight={600}
                        sx={{ display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
                        {topicLabel(document, "titles")}
                      </Typography>
                      {topicLabel(document, "titles") !== document.source_relpath && (
                        <Typography component="span" display="block" variant="caption" color="text.secondary" noWrap>
                          {document.source_relpath}
                        </Typography>
                      )}
                    </ButtonBase>
                    {single && <Button color="secondary" size="small" onClick={() => onOpen(document.file_id)}>Open</Button>}
                  </Stack>
                ))}
                {reviewLimit < files.length && <MoreRows cursor={reviewLimit} load={() => setReviewLimit(reviewLimit + 24)} />}
              </Box>
            </>
          )}
          {selected.size > 0 && !preview.length && (
            <Stack direction="row" gap={0.5} flexWrap="wrap" sx={{ p: 1, borderTop: 1, borderColor: "divider" }}>
              <Button variant="contained" size="small" disabled={busy}
                onClick={() => { setError(""); setSaveMode("new"); }}>
                Save {selected.size} to collection
              </Button>
              <Button size="small" color="secondary" disabled={busy} onClick={() => {
                setSelected(new Set());
                setOnlySelected(false);
                dismissPreview();
              }}>Clear</Button>
            </Stack>
          )}
          {notice && <Alert severity="success" onClose={() => setNotice("")}>{notice}</Alert>}
        </Paper>
      </Box>
      <Dialog open={saveMode !== null} onClose={() => !busy && setSaveMode(null)}
        fullWidth maxWidth="xs" aria-labelledby="save-topic-title">
        <DialogTitle id="save-topic-title">Save {selected.size} selected {selected.size === 1 ? "file" : "files"}</DialogTitle>
        <DialogContent>
          <Stack gap={2} sx={{ pt: 1 }}>
            {collections.collections.length > 0 && (
              <ToggleButtonGroup size="small" value={saveMode} exclusive aria-label="Collection destination"
                onChange={(_, mode) => { if (mode) { setSaveMode(mode); setError(""); } }}
                disabled={busy} sx={{ "& button": { textTransform: "none" } }}>
                <ToggleButton value="new">New collection</ToggleButton>
                <ToggleButton value="existing">Existing collection</ToggleButton>
              </ToggleButtonGroup>
            )}
            {saveMode === "existing" ? (
              <TextField select size="small" label="Existing collection" value={target}
                disabled={busy} onChange={(e) => setTarget(e.target.value)}>
                {collections.collections.map(c => <MenuItem key={c.id} value={c.id}>{c.name}</MenuItem>)}
              </TextField>
            ) : (
              <TextField label={collections.privateByDefault ? "New private collection name" : "New collection name"}
                size="small" value={name} disabled={busy} autoFocus inputProps={{ maxLength: 150 }}
                onChange={e => setName(e.target.value)} />
            )}
            {error && <Alert severity="error">{error} Your selection is preserved.</Alert>}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button disabled={busy} onClick={() => setSaveMode(null)}>Cancel</Button>
          <Button variant="contained" disabled={busy || !selected.size || !(saveMode === "new" ? name.trim() : target)}
            onClick={() => void save(saveMode === "new")}>
            {busy ? "Saving…" : saveMode === "new" ? "Create collection" : "Add to collection"}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
}

class ExplorerViewBoundary extends Component<
  { children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? (
      <Alert severity="error">
        This explorer view could not be displayed. Search and collection
        controls remain available.{" "}
        <Button onClick={() => this.setState({ failed: false })}>
          Retry view
        </Button>
      </Alert>
    ) : (
      this.props.children
    );
  }
}
