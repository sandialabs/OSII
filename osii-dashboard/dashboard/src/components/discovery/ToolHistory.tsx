import { useEffect, useMemo, useState } from "react";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle, LinearProgress,
  List, ListItemButton, ListItemText, Stack, TextField, Typography } from "@mui/material";
import { useInfiniteQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { apiJson } from "../../api/client";
import { libraryId, libraryKey } from "../../api/librarySession";
import { listProcessingRuns } from "../../api/queue";
import type { ScopeDescribeRequest } from "../../api/types";
import { buildRunRoute, buildScopedRoute, buildScopeProcessorRoute, READ_WIKIS_PATH,
  SUGGEST_METADATA_PATH, SUMMARIZE_FILE_PATH, wikiRunRoute } from "../../utils/routes";
import { MoreRows, ProgressiveList } from "../MoreRows";
import { browserPage, removeBrowserItem, saveBrowserItem, type BrowserItem, type Cursor } from "./browserHistory";
import { ConfirmRemoval, HistoryButton, useSourceLabels } from "./HistoryControls";
import { askParams, questionSource, scopeKey, type SourceKey } from "./sources";

const titles = {
  files: "Recent files",
  wiki: "Wikis", processor: "Processor", ask: "Document Q&A", ocr: "OCR Workbench",
  metadata: "Suggest metadata", summary: "Create a summary", index: "Search index", read: "Read files",
  topics: "Explore Topics", overview: "Analyze Library", collections: "Collection Builder", viewer: "Data Viewer",
};
type Tool = keyof typeof titles;
type View = { title: string; to: string; source?: SourceKey; detail?: string };
export type RecentItem = BrowserItem & {
  select?: () => void; remove?: () => void | Promise<void>; run?: string;
};
type Run = {
  id: string; updated: string; title?: string; scope?: ScopeDescribeRequest;
  status: string; method?: string; total?: number; file?: string;
};
const viewKey = (tool: Tool) => libraryKey("osii:recent-views:" + tool);

function views(tool: Tool): RecentItem[] {
  if (!libraryId()) return [];
  try {
    const rows = JSON.parse(localStorage.getItem(viewKey(tool)) ?? "[]") as RecentItem[];
    return rows.filter(row => typeof row.updated === "string" && typeof row.to === "string" && /^\/[a-z]/.test(row.to) && typeof row.title === "string");
  } catch { return []; }
}

// Lightweight links for views that don't produce a durable job. Never store
// document contents, database queries or returned records here.
export function rememberView(tool: Tool, view: View) {
  if (!libraryId()) return;
  const row = { ...view, id: view.to, updated: new Date().toISOString() };
  void saveBrowserItem(tool, row).catch(() => {
    // Keep the existing browser fallback if IndexedDB is unavailable.
    try {
      localStorage.setItem(viewKey(tool), JSON.stringify([row, ...views(tool).filter(v => v.to !== view.to)]));
    } catch { /* Browsing still works with storage disabled. */ }
  });
}

export function useRecentView(tool: Tool, view?: View) {
  const { title, to, source, detail } = view ?? {};
  useEffect(() => {
    if (title && to) rememberView(tool, { title, to, source, detail });
  }, [tool, title, to, source?.id, source?.kind, detail]);
}

function runItem(tool: Tool, run: Run): RecentItem {
  const { id, updated, scope, method, status } = run;
  const source = scope && scopeKey(scope);
  let to = buildRunRoute(id);
  if (source && tool === "ask") {
    const params = askParams(questionSource(source));
    params.set("analysis", id);
    to = "/tools/ask?" + params;
  } else if (scope && status === "done") {
    if (tool === "wiki") to = buildScopedRoute(READ_WIKIS_PATH, scope, { method });
    if (tool === "processor" && method) to = buildScopedRoute(buildScopeProcessorRoute(method), scope, { file: run.file });
    if (tool === "metadata") to = buildScopedRoute(SUGGEST_METADATA_PATH, scope);
    if (tool === "summary") to = buildScopedRoute(SUMMARIZE_FILE_PATH, scope);
    if (tool === "ocr" && scope.scope_type === "object") to = "/tools/ocr?file_id=" + encodeURIComponent(scope.file_id);
  }
  const title = run.title || (tool === "read" ? `Read ${run.total ?? 0} ${run.total === 1 ? "file" : "files"}` : titles[tool]);
  return { id, title, updated, source, to, run: buildRunRoute(id), detail: status === "done" ? "Completed" : status === "error" ? "Failed" : status };
}

type Props = {
  tool: Tool; title?: string; method?: string; extra?: (archive: BrowserItem[]) => RecentItem[];
  disabled?: boolean; openFile?: (id: string) => void;
};

function useRecentItems({ tool, method, extra }: Props, full: boolean) {
  const [revision, setRevision] = useState(0);
  const local = Boolean(libraryId());
  const browser = useInfiniteQuery({
    queryKey: ["tool-views", tool], staleTime: 0, retry: false, gcTime: 0,
    enabled: local && ["files", "topics", "viewer", "overview", "ocr", "wiki", "ask"].includes(tool),
    initialPageParam: undefined as Cursor | undefined,
    queryFn: ({ pageParam }) => browserPage(tool, pageParam),
    getNextPageParam: page => page.next,
  });
  const runs = useInfiniteQuery({
    queryKey: ["tool-history", tool, method], staleTime: 0, retry: false, gcTime: 0,
    enabled: tool === "wiki" || (local && !["files", "topics", "overview", "collections", "viewer"].includes(tool)),
    initialPageParam: 0,
    queryFn: async ({ signal, pageParam }) => {
      if (!local) {
        const { runs } = await listProcessingRuns();
        return { more: false, items: runs.filter(run => wikiRunRoute(run)).map(run => runItem("wiki", {
          id: run.id, status: run.status, title: run.tool_label, method: run.tool_id,
          scope: run.scope, updated: run.finished_at ?? run.created_at,
        })) };
      }
      const params = new URLSearchParams({ offset: String(pageParam) });
      if (method) params.set("method", method);
      const { items, more } = await apiJson<{ items: Run[]; more: boolean }>(
        "/api/work-history/runs/" + tool + "?" + params, { signal });
      return { more, items: items.map(run => runItem(tool, run)) };
    },
    getNextPageParam: (last, _, offset) => last.more && last.items.length ? offset + last.items.length : undefined,
  });
  const browserItems = useMemo<RecentItem[]>(() => {
    const archived = browser.data?.pages.flatMap(page => page.items) ?? [];
    if (extra) return extra(archived);
    return [...archived, ...views(tool)].filter(item => item.to && /^\/[a-z]/.test(item.to)).map(item => ({
      ...item, remove: async () => {
        if (archived.some(row => row.id === item.id)) await removeBrowserItem(tool, item.id);
        const old = views(tool);
        if (old.some(row => row.id === item.id))
          localStorage.setItem(viewKey(tool), JSON.stringify(old.filter(row => row.id !== item.id)));
      },
    }));
  }, [tool, browser.data, extra, revision]);
  const items = [...browserItems, ...(runs.data?.pages.flatMap(page => page.items) ?? [])]
    .sort((a, b) => b.updated.localeCompare(a.updated));
  // The wiki landing page shows destinations. Full history keeps every job,
  // including repeated attempts to produce the same document.
  const seen = new Set<string>();
  const rows = items.filter(item => {
    const key = full ? item.id : item.to ?? item.id;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  const label = useSourceLabels(rows.map(item => item.source));
  const sources = [browser, runs];
  const busy = sources.some(s => s.isFetching);
  const failed = sources.some(s => s.isError);
  const more = full && sources.some(s => s.hasNextPage);
  const load = () => sources.forEach(s => {
    if (s.hasNextPage && !s.isFetching) void s.fetchNextPage();
  });
  const retry = () => sources.forEach(s => { if (s.isError) void s.refetch(); });
  const removed = async (row: RecentItem) => {
    await row.remove?.();
    setRevision(n => n + 1);
    if (browser.data) await browser.refetch();
  };
  return { rows, label, busy, failed, more, load, retry, removed };
}

export function RecentItems({ close, ...props }: Props & { close?: () => void }) {
  const { tool, openFile } = props;
  const [filter, setFilter] = useState("");
  const { rows, label, busy, failed, more, load, retry, removed } = useRecentItems(props, !!close);
  const visible = rows.filter(row => [row.title, label(row.source), row.detail].join(" ").toLocaleLowerCase()
    .includes(filter.trim().toLocaleLowerCase()));
  return <>
    {close && <TextField size="small" fullWidth label={tool === "files" ? "Find recent files" : "Find in history"} value={filter} sx={{ my: 1 }}
      onChange={event => setFilter(event.target.value)} />}
    {busy && <LinearProgress />}
    {failed && <Alert severity="warning" action={<Button onClick={retry}>Retry</Button>}>
      Could not load all activity.</Alert>}
    {!visible.length && !busy && !failed && !more && <Typography variant="body2" color="text.secondary">
      {filter ? "No matches." : tool === "files" ? "No recent files in this library." : "No recent activity in this library."}
    </Typography>}
    <List dense disablePadding>
      <ProgressiveList items={visible} size={12} render={row => {
        const text = <ListItemText primary={row.title} sx={{ overflowWrap: "anywhere" }}
          secondary={[label(row.source), row.detail, row.updated && new Date(row.updated).toLocaleString()].filter(Boolean).join(" · ")} />;
        const file = row.source?.kind === "object" && row.source.id;
        const activate = () => {
          if (file && openFile) openFile(file);
          else row.select?.();
          close?.();
        };
        return <Stack key={row.id} direction="row" alignItems="center" sx={{ borderBottom: 1, borderColor: "divider" }}>
          {row.to && !(file && openFile) ? <ListItemButton component={Link} to={row.to} onClick={close}>{text}</ListItemButton>
            : <ListItemButton onClick={activate}>{text}</ListItemButton>}
          {close && row.run && row.to !== row.run && <Button component={Link} to={row.run} onClick={close}
            size="small" sx={{ textTransform: "none" }}>Run</Button>}
          {close && row.remove && <ConfirmRemoval label={"Remove " + row.title} detail={row.title}
            question={tool === "ask" ? "Remove this question and answer?" : "Remove this link from history?"}
            remove={() => removed(row)} />}
        </Stack>;
      }} />
    </List>
    {more && !failed && <MoreRows cursor={rows.length} busy={busy} load={load} />}
  </>;
}

export function ToolHistory(props: Props) {
  const [open, setOpen] = useState(false);
  if (!libraryId()) return null;
  const close = () => setOpen(false);
  const label = props.tool === "files" ? titles.files : undefined;
  return <>
    <HistoryButton label={label} open={() => setOpen(true)} disabled={props.disabled} />
    <Dialog open={open} onClose={close} fullWidth maxWidth="sm">
      <DialogTitle>{label ?? (props.title ?? titles[props.tool]) + " history"}</DialogTitle>
      <DialogContent>{open && <RecentItems {...props} close={close} />}</DialogContent>
      <DialogActions><Button onClick={close}>Close</Button></DialogActions>
    </Dialog>
  </>;
}
