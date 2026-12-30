import { desktop } from "../../desktop/workspaces";
import { useState } from "react";
import { Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle,
  IconButton, Paper, Stack, TextField, Tooltip, Typography } from "@mui/material";
import Add from "@mui/icons-material/Add";
import EditOutlined from "@mui/icons-material/EditOutlined";
import { defaultStyle, LibraryMark, LibraryStylePicker } from "../LibraryStyle";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { addLibrary, librariesKey, listLibraries, openLibrary, editLibrary, type Library } from "../../../api/libraries";
import { FolderPathField } from "../../../components/discovery/FolderPicker";
import { QUEUE_ACTIVITY_PATH } from "../../../utils/routes";

export default function LibrariesPage() {
  const [params] = useSearchParams();
  const intake = params.get("mode") === "advanced" ? "/intake/advanced" : "/intake";
  const list = useQuery({ queryKey: librariesKey, queryFn: listLibraries, refetchOnMount: "always", retry: false });
  const [edit, setEdit] = useState<Partial<Library> | null>(null);
  const style = { emoji: edit?.emoji ?? defaultStyle.emoji, color: edit?.color ?? defaultStyle.color };
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const begin = (item: Partial<Library> | null) => { setError(""); setEdit(item); };
  const perform = async (operation: () => Promise<void>) => {
    setError(""); setBusy(true);
    try { await operation(); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  };
  const chooseLibrary = desktop?.chooseLibrary;
  if (chooseLibrary) return <Stack spacing={1.5} alignItems="start">
    <Typography variant="h5" component="h1" fontWeight={700}>Libraries</Typography>
    <Typography>Open or create a library in a separate folder. Your current library stays saved.</Typography>
    <Button variant="contained" disabled={busy} onClick={() => void perform(chooseLibrary)}>Choose library</Button>
    <Button component={Link} to={intake}>Back to Intake</Button>
    {error && <Alert severity="error">{error}</Alert>}
  </Stack>;
  const save = () => perform(async () => {
    if (!edit) return;
    if (edit.id) await editLibrary(edit.id, edit.name!.trim(), style);
    else {
      const created = await addLibrary(edit.name?.trim() || suggested, edit.path!.trim(), style);
      setEdit(null);
      // Registration can succeed even when active work prevents switching.
      await list.refetch();
      await openLibrary(created.id, intake);
      return;
    }
    setEdit(null);
    await list.refetch();
  });
  const suggested = edit?.path?.trim().split(/[\\/]/).filter(Boolean).pop() ?? "";
  return <Stack spacing={1.5} maxWidth={1000} mx="auto" sx={{
    "& .MuiButton-root": { textTransform: "none" }, "& .MuiButton-outlinedPrimary": { color: "secondary.main" },
  }}>
    <Stack direction="row" alignItems="center" justifyContent="space-between">
      <Typography variant="h5" component="h1" fontWeight={700}>Libraries</Typography>
      <Button variant="contained" startIcon={<Add />} onClick={() => begin({})} disabled={busy || !list.data}>Add library</Button>
    </Stack>
    <Typography variant="body2" color="text.secondary">
      Each library starts at one folder or drive. Use separate libraries for documents you want to analyze separately.
      Collections group related files within a library.
    </Typography>
    {list.data === null && <Alert severity="info">This deployment uses one library.</Alert>}
    {list.isError && <Alert severity="error">{list.error.message}</Alert>}
    {error && !edit && <Alert severity="warning" action={<Button component={Link} to={QUEUE_ACTIVITY_PATH}>Queue</Button>}>{error}</Alert>}
    {list.data?.items.map(item => {
      const active = item.id === list.data?.active;
      return <Paper key={item.id} component="section" aria-label={item.name} variant="outlined"
        sx={{ p: 1.5, borderLeft: "5px solid", borderLeftColor: item.color, bgcolor: active ? "action.hover" : undefined }}>
        <Stack direction="row" gap={1.25} flexWrap="wrap" alignItems="center">
          <LibraryMark library={item} />
          <Box sx={{ flex: "1 1 280px", minWidth: 0, overflowWrap: "anywhere" }}>
            <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
              <Typography component="h2" fontWeight={700}>{item.name}</Typography>
              {active && <Chip size="small" color="primary" label="Current" />}
              <Typography variant="body2">{item.files == null ? "Catalog unavailable" : `${item.files.toLocaleString()} ${item.files === 1 ? "file" : "files"}`}</Typography>
            </Stack>
            <Typography variant="body2" color="text.secondary">
              {item.id === "default" ? "Original library · " : ""}{item.path}
            </Typography>
          </Box>
          <Tooltip title="Edit library"><IconButton aria-label={`Edit ${item.name}`} size="small" disabled={busy}
            onClick={() => begin(item)}><EditOutlined fontSize="small" /></IconButton></Tooltip>
          {active ? <>
            <Button size="small" variant="contained" component={Link} to={intake}>Intake &amp; Setup</Button>
            <Button variant="outlined" size="small" component={Link} to="/browse">Browse</Button>
          </> : <Button variant="outlined" size="small" disabled={busy || item.files == null}
            onClick={() => void perform(() => openLibrary(item.id, intake))}>Open</Button>}
        </Stack>
      </Paper>;
    })}
    <Dialog open={Boolean(edit)} onClose={() => !busy && begin(null)} fullWidth maxWidth="sm"
      sx={{ "& .MuiButton-root": { textTransform: "none" }, "& .MuiButton-textPrimary": { color: "secondary.main" } }}>
      <DialogTitle>{edit?.id ? "Edit library" : "Add library"}</DialogTitle>
      <DialogContent><Stack spacing={2} pt={1}>
        {edit && !edit.id && <FolderPathField label="Document folder" disabled={busy}
          value={edit.path ?? ""} onChange={path => setEdit(current => current && { ...current, path })} />}
        <Stack direction="row" alignItems="center" spacing={1}>
          <LibraryMark library={style} />
          <TextField fullWidth size="small" label="Library name" placeholder={suggested} value={edit?.name ?? suggested} inputProps={{ maxLength: 120 }}
            onChange={event => setEdit({ ...edit, name: event.target.value })} />
        </Stack>
        <LibraryStylePicker value={style} onChange={value => setEdit({ ...edit, ...value })} />
        {error && <Alert severity="error">{error}</Alert>}
      </Stack></DialogContent>
      <DialogActions>
        <Button onClick={() => begin(null)} disabled={busy}>Cancel</Button>
        <Button color="secondary" variant="contained" disabled={busy || (edit?.id ? !edit.name?.trim() : !edit?.path?.trim() || (!edit.name?.trim() && !suggested))}
          onClick={() => void save()}>{edit?.id ? "Save changes" : "Add and open"}</Button>
      </DialogActions>
    </Dialog>
  </Stack>;
}
