import { useQueries } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Alert, Button, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, Typography } from "@mui/material";
import DeleteOutline from "@mui/icons-material/DeleteOutline";
import HistoryOutlined from "@mui/icons-material/HistoryOutlined";
import { keyOf, resolveSources, sourceNames, type SourceKey } from "./sources";

export function HistoryButton({ label = "History", open, disabled }: {
  label?: string; open: () => void; disabled?: boolean;
}) {
  return <Button size="small" color="secondary" aria-label={label} aria-haspopup="dialog" title={label}
    sx={{ textTransform: "none", flexShrink: 0, minWidth: 32, gap: 0.75, "& span": { display: { xs: "none", sm: "inline" } } }}
    disabled={disabled} onClick={open}><HistoryOutlined fontSize="small" /><span>{label}</span></Button>;
}

// A second, separate target keeps a double click on the bin from confirming.
export function ConfirmRemoval({ label, question, detail, action = "Remove", disabled, remove }: {
  label: string; question: string; detail: string; action?: string; disabled?: boolean;
  remove: () => void | Promise<void>;
}) {
  const title = useId();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const close = () => { if (!busy) { setOpen(false); setError(""); } };
  return <>
    <IconButton size="small" aria-label={label} title={label} disabled={disabled} onClick={() => setOpen(true)}>
      <DeleteOutline fontSize="small" />
    </IconButton>
    {open && <Dialog open onClose={close} aria-labelledby={title} maxWidth="xs" fullWidth>
      <DialogTitle id={title}>{question}</DialogTitle>
      <DialogContent>
        <Typography variant="body2" sx={{ overflowWrap: "anywhere", whiteSpace: "pre-wrap" }}>{detail}</Typography>
        {error && <Alert severity="error">{error}</Alert>}
      </DialogContent>
      <DialogActions>
        <Button autoFocus disabled={busy} onClick={close}>Cancel</Button>
        <Button variant="contained" color="error" disabled={busy} onClick={async () => {
          setBusy(true);
          try { await remove(); setOpen(false); }
          catch (err) { setError("Could not remove this item. " + (err as Error).message); }
          finally { setBusy(false); }
        }}>{action}</Button>
      </DialogActions>
    </Dialog>}
  </>;
}

// Resolve current names in batches. Missing or renamed sources still have history.
export function useSourceLabels(keys: (SourceKey | undefined)[]) {
  const unique = new Map<string, SourceKey>();
  for (const key of keys) {
    if (key?.id && ["object", "folder", "collection"].includes(key.kind)) unique.set(keyOf(key), key);
  }
  const all = [...unique.values()];
  const batches = [];
  for (let i = 0; i < all.length; i += 48) {
    const batch = all.slice(i, i + 48);
    batches.push({
      queryKey: ["sources", "history", batch], staleTime: 30_000,
      queryFn: ({ signal }: { signal: AbortSignal }) => resolveSources(batch, signal),
    });
  }
  const results = useQueries({ queries: batches });
  const labels = new Map(results.flatMap(result => result.data?.items ?? []).map(row => [keyOf(row), row.path || row.label]));
  return (key?: SourceKey) => key ? [sourceNames[key.kind], labels.get(keyOf(key))].filter(Boolean).join(" · ") : "";
}
