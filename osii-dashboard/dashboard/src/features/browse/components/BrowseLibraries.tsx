import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle,
  IconButton, ListItemText, Menu, MenuItem, TextField, Tooltip,
} from "@mui/material";
import CreateNewFolderOutlined from "@mui/icons-material/CreateNewFolderOutlined";
import MoreHoriz from "@mui/icons-material/MoreHoriz";
import {
  addBrowseLibrary, renameBrowseLibrary, removeBrowseLibrary, type BrowseLibrary,
} from "../../../api/catalogBrowse";
import { FolderPathField } from "../../../components/discovery/FolderPicker";

export const browseLibrariesKey = ["catalog-browse-libraries"];

export function BrowseLibraries({ items, selected, onSelect }: {
  items: BrowseLibrary[];
  selected?: BrowseLibrary;
  onSelect: (id: string) => void;
}) {
  const client = useQueryClient();
  const [dialog, setDialog] = useState<"add" | "rename" | null>(null);
  const [menu, setMenu] = useState<HTMLElement | null>(null);
  const [name, setName] = useState("");
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async (request: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await client.cancelQueries({ queryKey: browseLibrariesKey });
      await request();
      void client.invalidateQueries({ queryKey: browseLibrariesKey });
      setDialog(null);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const setItem = (item: BrowseLibrary) => client.setQueryData<{ items: BrowseLibrary[] }>(browseLibrariesKey, current => {
    const previous = current?.items ?? [];
    return { items: previous.some(row => row.id === item.id)
      ? previous.map(row => row.id === item.id ? item : row) : [...previous, item] };
  });
  const close = () => { if (!busy) { setDialog(null); setError(null); } };
  const rename = (event: FormEvent) => {
    event.preventDefault();
    if (!selected || !name.trim()) return;
    void save(async () => { setItem(await renameBrowseLibrary(selected.id, name)); });
  };

  return <>
    <TextField select size="small" label="Saved folders" value={selected?.id ?? ""}
      sx={{ minWidth: 145, maxWidth: { xs: 200, sm: 270 } }} title={selected?.path}
      InputLabelProps={{ shrink: true }}
      SelectProps={{ displayEmpty: true, renderValue: () => selected?.name ?? "All folders" }}
      onChange={event => { setError(null); onSelect(event.target.value); }}>
      <MenuItem value="">All folders</MenuItem>
      {items.map(item => <MenuItem key={item.id} value={item.id}>
        <ListItemText primary={item.name} secondary={item.path} secondaryTypographyProps={{ sx: { overflowWrap: "anywhere" } }}
          sx={{ whiteSpace: "normal" }} />
      </MenuItem>)}
    </TextField>
    <Tooltip title="Add shortcut">
      <IconButton size="small" aria-label="Add shortcut" disabled={busy}
        onClick={() => { setPath(""); setError(null); setDialog("add"); }}>
        <CreateNewFolderOutlined />
      </IconButton>
    </Tooltip>
    {selected && !selected.is_default && <Tooltip title="Shortcut options">
      <IconButton size="small" aria-label="Shortcut options" aria-haspopup="menu" aria-expanded={Boolean(menu)}
        disabled={busy} onClick={event => setMenu(event.currentTarget)}><MoreHoriz /></IconButton>
    </Tooltip>}
    <Menu anchorEl={menu} open={Boolean(menu)} onClose={() => setMenu(null)}>
      <MenuItem onClick={() => {
        setMenu(null); setError(null); setName(selected?.name ?? ""); setDialog("rename");
      }}>Rename shortcut</MenuItem>
      <MenuItem onClick={() => {
        setMenu(null);
        if (!selected) return;
        void save(async () => {
          await removeBrowseLibrary(selected.id);
          client.setQueryData<{ items: BrowseLibrary[] }>(browseLibrariesKey, current =>
            ({ items: (current?.items ?? []).filter(row => row.id !== selected.id) }));
          onSelect("");
        });
      }}>Remove shortcut</MenuItem>
    </Menu>
    {error && !dialog && <Alert severity="error" sx={{ py: 0 }}>{error}</Alert>}
    {dialog === "add" && <Dialog open onClose={close} fullWidth maxWidth="sm">
      <DialogTitle>Add shortcut</DialogTitle>
      <DialogContent>
        <Box pt={1}><FolderPathField label="Folder path" value={path} onChange={setPath} disabled={busy} /></Box>
        {error && <Alert severity="error" sx={{ mt: 1 }}>{error}</Alert>}
      </DialogContent>
      <DialogActions>
        <Button disabled={busy} onClick={close}>Cancel</Button>
        <Button variant="contained" disabled={busy || !path.trim()} onClick={() => void save(async () => {
          const item = await addBrowseLibrary(path.trim());
          setItem(item);
          onSelect(item.id);
        })}>Add shortcut</Button>
      </DialogActions>
    </Dialog>}
    <Dialog open={dialog === "rename"} onClose={close} fullWidth maxWidth="xs">
      <Box component="form" onSubmit={rename}>
        <DialogTitle>Rename shortcut</DialogTitle>
        <DialogContent>
          <TextField autoFocus fullWidth size="small" label="Shortcut name" value={name} sx={{ mt: 1 }}
            inputProps={{ maxLength: 120 }} onChange={event => setName(event.target.value)} />
          {error && <Alert severity="error" sx={{ mt: 1 }}>{error}</Alert>}
        </DialogContent>
        <DialogActions>
          <Button onClick={close} disabled={busy}>Cancel</Button>
          <Button type="submit" variant="contained" disabled={busy || !name.trim()}>Save name</Button>
        </DialogActions>
      </Box>
    </Dialog>
  </>;
}
