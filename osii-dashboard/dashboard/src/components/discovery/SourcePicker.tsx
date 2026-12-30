import { MoreRows } from "../MoreRows";
import { useEffect, useState } from "react";
import {
  Alert, Box, Button, ButtonBase, Dialog, DialogActions, DialogContent, DialogTitle,
  IconButton, InputAdornment, LinearProgress, Stack, TextField, Tooltip, Typography,
} from "@mui/material";
import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import Search from "@mui/icons-material/Search";
import Folder from "@mui/icons-material/FolderOutlined";
import File from "@mui/icons-material/DescriptionOutlined";
import Collection from "@mui/icons-material/LayersOutlined";
import Library from "@mui/icons-material/LocalLibraryOutlined";
import Scan from "@mui/icons-material/DocumentScannerOutlined";
import Files from "@mui/icons-material/FileCopyOutlined";
import Down from "@mui/icons-material/ExpandMore";
import Right from "@mui/icons-material/ChevronRight";
import Back from "@mui/icons-material/ArrowBack";
import Check from "@mui/icons-material/Check";
import Close from "@mui/icons-material/Close";
import { apiJson } from "../../api/client";
import { useFilePreviews } from "../../hooks/useFileDisplay";
import { fileSelection, keyOf, librarySource, loadFiles, recentKeys, rememberSource, resolveRecent, resolveSources,
  sourceNames, type Source, type SourceKey, type SourceKind } from "./sources";

const icons = { root: Library, folder: Folder, object: File, collection: Collection, scan: Scan, selection: Files };
const names = { object: "Files", folder: "Folders", collection: "Collections", scan: "Scans" };
const pageSize = 12;
type Category = keyof typeof names;
type Props = {
  value: SourceKey; label: string; disabled?: boolean; allowed: readonly SourceKind[];
  scans?: Source[]; onPick: (key: SourceKey, row?: Source) => void;
};
const catalogKey = (key: SourceKey) => ["object", "folder", "collection"].includes(key.kind);
const countLabel = (n: number) => n.toLocaleString() + (n === 1 ? " file" : " files");

function sourceDetail(row: Source) {
  return [sourceNames[row.kind], row.path, row.status === "metadata_only" && "Metadata only",
    row.count != null && countLabel(row.count), row.description]
    .filter(Boolean).join(" · ");
}

function SourceRow({ row, multi, checked, select, browse, excerpt }: {
  row: Source; multi: boolean; checked: boolean; select: () => void; browse?: () => void; excerpt?: string;
}) {
  const Icon = icons[row.kind];
  const detail = sourceDetail(row);
  return <Stack direction="row" alignItems="center" sx={{ borderBottom: 1, borderColor: "divider" }}>
    <ButtonBase aria-pressed={multi ? checked : undefined} onClick={select} sx={{
      textAlign: "left", flex: 1, minWidth: 0, gap: 1.25, px: 1, py: 1, borderRadius: 1,
      bgcolor: checked ? "action.selected" : undefined, "&:hover": { bgcolor: "action.hover" },
    }}>
      {excerpt ? <Box aria-hidden sx={{ flexShrink: 0, width: 34, height: 42, overflow: "hidden",
        fontSize: 5, lineHeight: 1.2, color: "text.secondary", border: 1, borderColor: "divider",
        p: .5, overflowWrap: "anywhere", bgcolor: "background.paper" }}>{excerpt}</Box>
        : <Icon color={row.kind === "folder" || row.kind === "scan" ? "warning" : "secondary"} sx={{ width: 34 }} />}
      <Box sx={{ flex: 1, minWidth: 0, overflowWrap: "anywhere" }}>
        <Typography fontSize={14} fontWeight={650}>{row.label}</Typography>
        <Typography display="block" variant="caption" color="text.secondary">{detail}</Typography>
      </Box>
      {multi ? <Box sx={{ width: 20, height: 20, border: 1, borderColor: checked ? "secondary.main" : "divider",
        borderRadius: .75, display: "grid", placeItems: "center" }}>{checked && <Check color="secondary" sx={{ fontSize: 17 }} />}</Box>
        : checked ? <Check color="secondary" fontSize="small" /> : !browse && <Right color="action" fontSize="small" />}
    </ButtonBase>
    {browse && <Button size="small" color="secondary" onClick={browse} aria-label={"Browse " + row.label}
      endIcon={<Right />} sx={{ textTransform: "none" }}>Browse</Button>}
  </Stack>;
}

function Finder({ value, onPick, allowed, scans = [], initial, close }: Props & { initial: string[]; close: () => void }) {
  const categories = (Object.keys(names) as Category[]).filter(kind => allowed.includes(kind));
  const [tab, setTab] = useState<Category | "all">(categories.length === 1 ? categories[0] : "all");
  const [path, setPath] = useState<Source[]>([]);
  const [term, setTerm] = useState("");
  const [query, setQuery] = useState("");
  const [draft, setDraft] = useState<Set<string> | null>(initial.length ? new Set(initial) : null);
  const [review, setReview] = useState(!!initial.length);
  const [recent] = useState(() => recentKeys().filter(item => allowed.includes(item.kind)));
  const folder = path[path.length - 1];
  const waiting = query !== term.trim();
  useEffect(() => {
    if (!waiting) return;
    const id = setTimeout(() => { setQuery(term.trim()); }, 200);
    return () => clearTimeout(id);
  }, [term, waiting]);

  const kinds = draft && tab !== "folder" ? ["object"] : folder ? categories.filter(kind => kind === "folder" || kind === "object")
    : (tab === "all" ? categories : [tab]).filter(kind => kind !== "scan");
  const showRecent = tab === "all" && !folder && !draft && !query && recent.length > 0;
  const saved = useQuery({
    queryKey: ["sources", "recent", recent], enabled: showRecent,
    queryFn: ({ signal }) => resolveRecent(recent, signal),
  });
  const limit = kinds.length > 1 ? 5 : pageSize;
  const reviewIds = review && draft ? [...draft] : [];
  const parent = folder?.id ?? (tab === "folder" && !query ? "" : undefined);
  const matches = (tab === "scan" || tab === "all" && !!query) && !draft
    ? scans.filter(row => (row.label + " " + row.description).toLowerCase().includes(query.toLowerCase())) : [];
  const page = useInfiniteQuery({
    queryKey: ["sources", "finder", kinds, parent, query, review, reviewIds, matches.map(row => row.id)],
    enabled: !waiting && (!!kinds.length || !!matches.length), initialPageParam: 0,
    queryFn: async ({ signal, pageParam: offset }): Promise<{ items: Source[]; more: boolean }> => {
      if (review) {
        const result = await resolveSources(reviewIds.slice(offset, offset + limit).map(id => ({ kind: "object", id })), signal);
        return { items: result.items, more: offset + limit < reviewIds.length };
      }
      const params = new URLSearchParams({ q: query, offset: String(offset), limit: String(limit) });
      if (parent !== undefined) params.set("parent", parent);
      kinds.forEach(kind => params.append("kind", kind));
      const result = kinds.length ? await apiJson<{ items: Source[]; more: boolean }>("/api/scopes/sources?" + params, { signal })
        : { items: [], more: false };
      return { items: [...result.items, ...matches.slice(offset, offset + limit)],
        more: result.more || matches.length > offset + limit };
    },
    getNextPageParam: (last, _, offset) => last.more ? offset + limit : undefined,
  });
  const recentRows = showRecent ? saved.data ?? [] : [];
  const rows = waiting ? [] : [...new Map([...recentRows, ...page.data?.pages.flatMap(part => part.items) ?? []]
    .map(item => [keyOf(item), item])).values()];
  const previews = useFilePreviews(rows.filter(item => item.kind === "object").map(item => item.id), true);
  const save = useMutation({ mutationFn: fileSelection, onSuccess: key => onPick(key) });
  function reset() {
    setTerm(""); setQuery(""); setPath([]); setReview(false); save.reset();
  }
  function select(row: Source) {
    if (!draft) { onPick(row, row); return; }
    if (row.kind !== "object") return;
    const next = new Set(draft);
    if (next.has(row.id)) next.delete(row.id); else next.add(row.id);
    setDraft(next);
    if (!next.size) setReview(false);
    save.reset();
  }
  const busy = !!kinds.length && (page.isPending || waiting);
  return <Dialog open fullWidth maxWidth="sm" onClose={close} aria-labelledby="choose-source-title"
    PaperProps={{ sx: { m: { xs: 1, sm: 3 }, width: { xs: "calc(100% - 16px)", sm: "100%" },
      "& .MuiButton-root": { textTransform: "none" } } }}>
    <DialogTitle id="choose-source-title" sx={{ display: "flex", alignItems: "center", py: 1.25, gap: 1 }}>
      {draft ? "Choose files" : "Choose a source"}
      <IconButton size="small" sx={{ ml: "auto" }} onClick={close} aria-label="Close source picker"><Close /></IconButton>
    </DialogTitle>
    <DialogContent dividers sx={{ px: { xs: 1.5, sm: 2.5 }, pt: 1.5 }}>
      {!review && <TextField fullWidth autoFocus size="small" value={term}
        placeholder={draft ? "Find files by name or path" : "Find by name or path"}
        inputProps={{ "aria-label": "Find sources", maxLength: 256 }}
        InputProps={{ startAdornment: <InputAdornment position="start"><Search fontSize="small" /></InputAdornment> }}
        onChange={e => { setTerm(e.target.value); setPath([]); }} />}
      <Stack direction="row" useFlexGap flexWrap="wrap" gap={.5} my={1} alignItems="center">
        {!draft && categories.length > 1 && (["all", ...categories] as const).map(key =>
          <Button size="small" key={key} color="secondary" variant={tab === key ? "contained" : "text"}
            sx={{ minWidth: 42 }} aria-pressed={tab === key} onClick={() => { setTab(key); setPath([]); }}>
            {key === "all" ? "All" : names[key]}
          </Button>)}
        {draft && <Button color="secondary" size="small" disabled={!draft.size && !review}
          onClick={() => { reset(); setTab("object"); setReview(!review); }}>{review ? "Add more files" : "Review selected files"}</Button>}
        {draft && !review && <Button size="small" color="secondary"
          onClick={() => { reset(); setTab(tab === "folder" ? "object" : "folder"); }}>
          {tab === "folder" ? "All files" : "Browse folders"}
        </Button>}
        {folder && <Stack width="100%" direction="row" alignItems="center" gap={1} flexWrap="wrap">
          <IconButton aria-label="Up one folder" onClick={() => { setPath(path.slice(0, -1)); }}><Back /></IconButton>
          <Typography variant="body2" sx={{ flex: 1, overflowWrap: "anywhere" }}>{folder.path}</Typography>
          {!draft && <Button size="small" color="secondary" onClick={() => select(folder)}>Use this folder</Button>}
        </Stack>}
      </Stack>
      {busy && <LinearProgress aria-label="Finding sources" />}
      {page.isError && <Alert severity="error" action={<Button onClick={() => void page.refetch()}>Retry</Button>}>{page.error.message}</Alert>}
      {!busy && !page.isError && !rows.length && <Typography variant="body2" color="text.secondary" py={2}>
        {query ? "No matching sources." : "No sources here yet."}
      </Typography>}
      {rows.map((item, i) => {
        const preview = item.kind === "object" ? previews.items[item.id] : null;
        const row = preview?.descriptive_title ? { ...item, label: preview.descriptive_title } : item;
        const heading = !i && recentRows.length ? "Recent" : i === recentRows.length && tab === "all" && !draft && !query ? "In this library" : "";
        const browse = row.kind === "folder" ? () => { reset(); setTab("folder"); setPath([...path, row]); } : undefined;
        return <Box key={keyOf(row)}>
          {heading && <Typography variant="caption" color="text.secondary" fontWeight={650}>{heading}</Typography>}
          <SourceRow row={row} multi={!!draft && !browse} checked={draft ? draft.has(row.id) : keyOf(value) === keyOf(row)}
            excerpt={preview?.text_preview} select={draft && browse ? browse : () => select(item)}
            browse={draft ? undefined : browse} />
        </Box>;
      })}
      {page.hasNextPage && !waiting && <MoreRows cursor={page.data?.pages.length ?? 0}
        load={() => void page.fetchNextPage()} busy={page.isFetching} failed={page.isFetchNextPageError} />}
      {save.error && <Alert severity="error">{save.error.message}</Alert>}
    </DialogContent>
    <DialogActions sx={{ flexWrap: "wrap", gap: 1, justifyContent: "space-between", px: 2 }}>
      {draft ? <>
        <Button onClick={() => { reset(); setTab("all"); setDraft(null); }}>Other sources</Button>
        <Button variant="contained" color="secondary" disabled={!draft.size || save.isPending}
          onClick={() => save.mutate([...draft])}>Use {countLabel(draft.size)}</Button>
      </> : <>
        {allowed.includes("root") && <Button color="secondary" startIcon={<Library />}
          onClick={() => select(librarySource)}>Entire library</Button>}
        {allowed.includes("selection") && <Button color="secondary" startIcon={<Files />}
          onClick={() => { reset(); setTab("object"); setDraft(new Set(value.kind === "object" ? [value.id] : [])); }}>
          {value.kind === "object" ? "Add another file" : "Choose several files"}</Button>}
        {!allowed.includes("root") && !allowed.includes("selection") && <Button onClick={close}>Cancel</Button>}
      </>}
    </DialogActions>
  </Dialog>;
}

export function SourcePicker(props: Props) {
  const { value, disabled, label, scans, allowed } = props;
  const [open, setOpen] = useState(false);
  const lookup = useQuery({
    queryKey: ["sources", "label", keyOf(value)], enabled: catalogKey(value) && !!value.id,
    queryFn: ({ signal }) => resolveSources([value], signal), staleTime: 30_000,
  });
  const selected = useQuery({
    queryKey: ["sources", "selection", value.id], enabled: value.kind === "selection",
    queryFn: ({ signal }) => loadFiles(value.id, signal), retry: false,
  });
  const current: Source | undefined = value.kind === "scan" ? scans?.find(s => s.id === value.id) ??
    { ...value, label: "Metadata scan", description: "Names, dates and sizes only" } :
    value.kind === "root" ? librarySource : lookup.data?.items[0];
  const title = !value.id ? allowed.length === 1 ? "Choose a " + sourceNames[value.kind].toLowerCase() : "Choose a source"
    : value.kind === "selection" ? selected.data ? countLabel(selected.data.file_ids.length) : "Selected files"
    : current?.label ?? (lookup.isFetching ? "Loading…" : "Source unavailable");
  const detail = !value.id ? label : value.kind === "selection" ? "One-off selection" :
    current ? sourceDetail(current) : sourceNames[value.kind];
  const Icon = icons[value.kind];
  useEffect(() => {
    if (current) rememberSource(current);
    else if (value.kind === "selection" && selected.data) rememberSource(value, selected.data.file_ids);
  }, [current?.kind, current?.id, value.kind, value.id, selected.data]);
  return <>
    <Tooltip title={title + " · " + detail}>
      <Button disabled={disabled || (value.kind === "selection" && selected.isPending)} color="secondary" variant="outlined" endIcon={<Down />} startIcon={<Icon />}
        aria-haspopup="dialog" aria-expanded={open} aria-label={label + " · " + title + " · " + detail}
        onClick={() => setOpen(true)} sx={{ textTransform: "none", maxWidth: "100%", minWidth: 0,
          justifyContent: "flex-start", py: .5, px: 1.25, bgcolor: "background.paper", "& .MuiButton-endIcon": { ml: "auto" } }}>
        <Box textAlign="left" sx={{ minWidth: 0, flex: 1, pr: 1 }}>
          <Typography component="span" display="block" variant="caption" lineHeight={1.3} noWrap>
            {value.id ? label + " · " + detail : label}</Typography>
          <Typography component="span" display="block" fontSize={14} fontWeight={650} lineHeight={1.4} noWrap>{title}</Typography>
        </Box>
      </Button>
    </Tooltip>
    {open && <Finder {...props} initial={selected.data?.file_ids ?? []} close={() => setOpen(false)}
      onPick={(key, row) => { setOpen(false); rememberSource(key); props.onPick(key, row); }} />}
  </>;
}

/** Metadata tools can compare saved scans with the processed library. */
export function LibrarySourcePicker({ scan, scans, onChange }: {
  scan?: string;
  scans: { id: string; created_at: string; files: number | null; status: string }[];
  onChange: (scan?: string) => void;
}) {
  return <Box sx={{ minWidth: 0, maxWidth: "min(100%, 310px)" }}>
    <SourcePicker label="Source" value={scan ? { kind: "scan", id: scan } : librarySource} allowed={["root", "scan"]}
      scans={scans.map(row => ({
        kind: "scan", id: row.id, label: new Date(row.created_at).toLocaleString(),
        count: row.files ?? undefined, description: row.status,
      }))}
      onPick={next => onChange(next.kind === "scan" ? next.id : undefined)} />
  </Box>;
}
