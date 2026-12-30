import { MoreRows } from "../MoreRows";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Box, Button, ButtonBase, Dialog, DialogActions, DialogContent, DialogTitle,
  LinearProgress, Stack, TextField, Typography } from "@mui/material";
import HistoryOutlined from "@mui/icons-material/HistoryOutlined";
import { ConfirmRemoval, HistoryButton, useSourceLabels } from "./HistoryControls";
import type { ScopeDescribeRequest } from "../../api/types";
import { scopeKey } from "./sources";
import { apiJson } from "../../api/client";
import { libraryId } from "../../api/librarySession";
import type { ActivityHistoryEntry } from "../../utils/activityHistory";

export type WorkKind = "search" | "chat" | "report";
type Item = { failed?: boolean; title: string; id: string; scope?: ScopeDescribeRequest; updated: string };
const endpoint = (kind: WorkKind) => "/api/work-history/" + kind;
const key = (kind: WorkKind) => ["saved-work", kind];
const labels = { chat: "chats", report: "reports", search: "searches" };

function fetchPage(kind: WorkKind, query: string, offset: number, signal: AbortSignal, limit = 20) {
  const params = new URLSearchParams({ order: "recent", offset: String(offset), limit: String(limit), q: query });
  return apiJson<{ items: Item[]; more: boolean; total: number }>(endpoint(kind) + "?" + params, { signal });
}

export function useSaveWork<T extends object>(kind: WorkKind) {
  const cache = useQueryClient();
  const [error, setError] = useState("");
  const pending = useRef(Promise.resolve());
  const delayed = useRef<{ id: string; timer: number; run: () => void } | null>(null);
  const flush = () => {
    if (!delayed.current) return;
    window.clearTimeout(delayed.current.timer);
    delayed.current.run();
    delayed.current = null;
  };
  useEffect(() => {
    window.addEventListener("pagehide", flush);
    return () => { window.removeEventListener("pagehide", flush); flush(); };
  }, []);
  function save(id: string, title: string, data: T, debounce = false) {
    if (delayed.current?.id !== id) flush();
    if (delayed.current) window.clearTimeout(delayed.current.timer);
    delayed.current = null;
    if (debounce) {
      delayed.current = { id, timer: window.setTimeout(flush, 450), run: () => write(id, title, data) };
    } else write(id, title, data);
  }
  function write(id: string, title: string, data: T) {
    if (!libraryId()) return;
    // A late write must never replace a newer turn or edit.
    pending.current = pending.current.then(async () => {
      await apiJson(endpoint(kind) + "/" + id, { method: "PUT", json: { title: title.slice(0, 400), data } });
      setError("");
      void cache.invalidateQueries({ queryKey: key(kind) });
    }).catch(error => setError("Could not save history. " + error.message));
  }
  return { save, error, flush, settle: () => { flush(); return pending.current; } };
}

type QuestionReuse<T> = {
  questions: (chat: T) => string[];
  select: (question: string) => void;
  shortcuts: { entries: ActivityHistoryEntry[]; remove: (id: string) => void };
};

export function WorkHistory<T>({ kind, restore, disabled, cards = false, onRemove, settle, restoreId, reuse }: {
  kind: WorkKind; restore: (data: T, id: string) => void; disabled?: boolean; cards?: boolean;
  restoreId?: string; onRemove?: (id: string) => void; settle?: () => Promise<void>;
  reuse?: QuestionReuse<T>;
}) {
  const enabled = Boolean(libraryId());
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [choices, setChoices] = useState<{ id: string; questions: string[] }>();
  const pendingQuestion = useRef("");
  const loading = useRef<AbortController | null>(null);
  const cache = useQueryClient();
  const path = endpoint(kind);
  const preview = useQuery({
    queryKey: [...key(kind), "preview"], enabled: enabled && cards,
    queryFn: ({ signal }) => fetchPage(kind, "", 0, signal, 4),
  });
  const page = useInfiniteQuery({
    queryKey: [...key(kind), "history", query], enabled: enabled && open, gcTime: 0,
    initialPageParam: 0, queryFn: ({ pageParam, signal }) => fetchPage(kind, query, pageParam, signal),
    getNextPageParam: (last, _, offset) => last.more && last.items.length ? offset + last.items.length : undefined,
  });
  const [params, setParams] = useSearchParams();
  const requested = enabled && !cards ? restoreId ?? params.get("saved") : null;
  const restoreRef = useRef(restore);
  restoreRef.current = restore;
  useEffect(() => {
    if (!requested || !/^[a-f0-9-]{36}$/i.test(requested)) return;
    let current = true;
    setBusy(true);
    apiJson<T>(path + "/" + requested).then(data => {
      if (!current) return;
      if (kind !== "search") {
        const remaining = new URLSearchParams(params);
        remaining.delete("saved");
        setParams(remaining, { replace: true });
      }
      restoreRef.current(data, requested);
    }).catch(() => {
      if (current) { setError("Could not open the saved item in this library."); setOpen(true); }
    }).finally(() => { if (current) setBusy(false); });
    return () => { current = false; setBusy(false); };
  }, [requested, path, kind]);
  const items = open ? page.data?.pages.flatMap(p => p.items) ?? [] : [];
  const visible = preview.data?.items ?? [];
  const source = (item: Item) => item.scope ? scopeKey(item.scope) : undefined;
  const label = useSourceLabels((open ? items : visible).map(source));
  if (!enabled && (!reuse || cards)) return null;
  // Keep older browser-only shortcuts reachable without repeating saved chats.
  const shortcuts = !reuse || !open || page.hasNextPage || page.isFetching ? [] :
    reuse.shortcuts.entries.filter(entry =>
      (!enabled || (!entry.threadId && !items.some(item => item.title === entry.text))) &&
      entry.text.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
  const close = () => {
    loading.current?.abort();
    setOpen(false); setQuery(""); setError(""); setChoices(undefined);
  };
  const choose = (text: string) => { pendingQuestion.current = text; close(); };
  const showAll = () => { setError(""); setOpen(true); };
  const load = async (item: Item, forReuse = false) => {
    if (forReuse && choices?.id === item.id) { setChoices(undefined); return; }
    setChoices(undefined);
    setError(""); setBusy(true);
    const request = new AbortController();
    loading.current = request;
    try {
      await settle?.();
      const data = await apiJson<T>(path + "/" + item.id, { signal: request.signal });
      if (forReuse && reuse) {
        const questions = reuse.questions(data).filter(text => text.trim());
        if (!questions.length) setError("This chat has no saved questions.");
        else if (questions.length === 1) choose(questions[0]);
        else setChoices({ id: item.id, questions });
        return;
      }
      restore(data, item.id);
      close();
    } catch (err) {
      if (!request.signal.aborted) setError((err as Error).message);
    } finally { loading.current = null; setBusy(false); }
  };
  const subtitle = (item: Item, date = false) => [item.failed && "Failed", label(source(item)),
    date && new Date(item.updated).toLocaleString()].filter(Boolean).join(" · ");
  const remove = (item: Item) => <ConfirmRemoval label={"Delete " + item.title}
    question={kind === "chat" ? "Delete this conversation?" : kind === "report" ? "Delete this saved report?" : "Remove this search?"}
    detail={item.title + "\n" + subtitle(item, true)} disabled={disabled || busy} remove={async () => {
      await settle?.();
      await apiJson(path + "/" + item.id, { method: "DELETE" });
      onRemove?.(item.id);
      await cache.invalidateQueries({ queryKey: key(kind) });
    }} />;
  const alert = error || page.error?.message;
  if (cards && !visible.length && !open && !preview.isError) return null;
  return <>
    {cards ? <Box>
      <Stack direction="row" gap={1} alignItems="center" mb={0.5}>
        <Typography component="h2" variant="subtitle2">Recent {labels[kind]}</Typography>
        <Button size="small" color="secondary" aria-haspopup="dialog" disabled={disabled || busy}
          onClick={showAll} sx={{ textTransform: "none", py: 0 }}>
          View all{preview.data?.total != null && " (" + preview.data.total.toLocaleString() + ")"}
        </Button>
      </Stack>
      <Box sx={{ display: "grid", gridTemplateColumns: { xs: "repeat(auto-fit,minmax(min(160px,100%),1fr))", sm: "repeat(auto-fit,minmax(min(205px,100%),1fr))" }, gap: 0.75 }}>
        {visible.map(item =>
          <Stack key={item.id} direction="row" alignItems="center" sx={{ minWidth: 0, border: 1, borderColor: "divider", borderRadius: 1, pr: 0.5 }}>
            <ButtonBase aria-label={item.title} onClick={() => void load(item)} disabled={disabled || busy}
              title={[item.title, subtitle(item, true)].filter(Boolean).join(" · ")} sx={{ minWidth: 0, flex: 1, gap: 0.75,
                pl: 1, py: 0.75, justifyContent: "start", textAlign: "left", "&:hover, &:focus-visible": { bgcolor: "action.hover" } }}>
              <HistoryOutlined color="secondary" fontSize="small" />
              <Box minWidth={0}>
                <Typography display="block" component="span" variant="body2" fontWeight={650} noWrap>{item.title}</Typography>
                <Typography display="block" component="span" variant="caption" color="text.secondary" noWrap>{subtitle(item)}</Typography>
              </Box>
            </ButtonBase>
            {remove(item)}
          </Stack>)}
      </Box>
      {!open && (error || preview.isError) && <Alert severity="warning">{error || preview.error?.message}</Alert>}
    </Box> : <HistoryButton disabled={disabled} open={showAll} />}
    <Dialog open={open} onClose={close} maxWidth="sm" fullWidth slotProps={{ transition: { onExited: () => {
      // Focus the composer after the dialog releases its focus trap.
      if (pendingQuestion.current) reuse?.select(pendingQuestion.current);
      pendingQuestion.current = "";
    } } }}>
      <DialogTitle sx={{ pb: 0.5 }}>
        {kind === "search" ? "Search history" : kind === "chat" ? "Chats in this library" : "Reports in this library"}
      </DialogTitle>
      <DialogContent>
        <TextField fullWidth size="small" label="Find in history" inputProps={{ maxLength: 200 }} sx={{ my: 1 }} value={query}
          onChange={e => { setQuery(e.target.value); setChoices(undefined); }} />
        {alert && <Alert severity="error">{alert}</Alert>}
        {(page.isFetching || busy) && <LinearProgress />}
        {items.map(item => <Box key={item.id} sx={{ borderBottom: 1, borderColor: "divider" }}>
          <Stack direction="row" alignItems="center" gap={.75} py={.75}>
            <ButtonBase disabled={busy} onClick={() => void load(item)} sx={{ textAlign: "left", flex: 1, minWidth: 0, justifyContent: "start" }}>
              <Box sx={{ overflowWrap: "anywhere" }}>
                <Typography component="span" variant="body2" fontWeight={650}>{item.title}</Typography>
                <Typography display="block" variant="caption" color="text.secondary">{subtitle(item, true)}</Typography>
              </Box>
            </ButtonBase>
            {reuse && <Button size="small" color="secondary" disabled={busy} sx={{ textTransform: "none" }}
              title="Reuse a question in the current chat" onClick={() => void load(item, true)}>Reuse</Button>}
            {remove(item)}
          </Stack>
          {choices?.id === item.id && <Stack role="group" aria-label="Choose a question" sx={{ pb: 1 }}>
            {choices.questions.map((text, index) => <Button key={index} size="small" color="secondary"
              sx={{ textTransform: "none", justifyContent: "start", textAlign: "left", overflowWrap: "anywhere" }}
              onClick={() => choose(text)}>{text}</Button>)}
          </Stack>}
        </Box>)}
        {shortcuts.map(entry => <Stack key={entry.id} direction="row" alignItems="center" py={.75}>
          <ButtonBase sx={{ flex: 1, minWidth: 0, textAlign: "left", justifyContent: "start" }} onClick={() => choose(entry.text)}>
            <Box sx={{ overflowWrap: "anywhere" }}>
              <Typography component="span" variant="body2">{entry.text}</Typography>
              <Typography display="block" variant="caption" color="text.secondary">Browser only · {new Date(entry.timestamp).toLocaleString()}</Typography>
            </Box>
          </ButtonBase>
          <Button size="small" color="secondary" sx={{ textTransform: "none" }} onClick={() => choose(entry.text)}>Reuse</Button>
          <ConfirmRemoval label={"Delete " + entry.text} question="Remove this shortcut?" detail={entry.text}
            remove={() => reuse?.shortcuts.remove(entry.id)} />
        </Stack>)}
        {!items.length && !shortcuts.length && !page.isFetching && !alert && <Typography variant="body2">{query ? "No matches." : "No saved history yet."}</Typography>}
        {page.hasNextPage && <MoreRows cursor={items.length} load={() => void page.fetchNextPage()}
          busy={page.isFetching} failed={page.isFetchNextPageError} />}
      </DialogContent>
      <DialogActions>
        {page.data?.pages[0].total != null && <Typography variant="caption" color="text.secondary" sx={{ pl: 2, mr: "auto" }}>
          {items.length.toLocaleString()} of {page.data.pages[0].total.toLocaleString()} {labels[kind]}
        </Typography>}
        <Button onClick={close}>Close</Button>
      </DialogActions>
    </Dialog>
  </>;
}
