import { ProgressiveList } from "../../../components/MoreRows";
import { useRef, useState, type ChangeEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  Alert, Box, Button, CircularProgress, Divider, List, ListItem, ListItemText, Menu, MenuItem, Paper, Stack, TextField, Typography,
} from "@mui/material";
import UploadFileOutlinedIcon from "@mui/icons-material/UploadFileOutlined";
import ExpandMore from "@mui/icons-material/ExpandMore";
import FolderOutlined from "@mui/icons-material/FolderOutlined";
import InsertDriveFileOutlined from "@mui/icons-material/InsertDriveFileOutlined";
import KeyboardOutlined from "@mui/icons-material/KeyboardOutlined";
import { useWorkbenchHome } from "../../../hooks/useWorkbenchHome";
import { LibraryMark } from "../../library/LibraryStyle";
import { librariesKey, listLibraries } from "../../../api/libraries";
import { libraryId } from "../../../api/librarySession";
import { uploadQueueFiles } from "../../../api/queue";
import { LocationBrowser, rememberFolderTree, rememberLastFolder } from "../../../components/discovery/LocationBrowser";
import { useDesktopPicker } from "../../../components/discovery/useDesktopPicker";
import { insideLibrary, mergePickedFiles, outsideLibraryMessage, type PickedFile } from "../../../domain/fileSelection";
import { IntakeStep } from "./IntakeOptions";
import type { IntakeFolder } from "../intakeSelection";

export function FileSelectionPanel({ files, onFiles, folder, onFolder, advanced = false, disabled = false, children }: {
  files: PickedFile[];
  onFiles: (files: PickedFile[]) => void;
  folder?: IntakeFolder | null;
  onFolder?: (folder: IntakeFolder | null) => void;
  advanced?: boolean;
  disabled?: boolean;
  children?: React.ReactNode;
}) {
  const libraries = useQuery({ queryKey: librariesKey, queryFn: listLibraries, enabled: Boolean(libraryId()), retry: false });
  const latestScan = useWorkbenchHome().data?.scans?.[0];
  const library = libraries.data?.items.find(item => item.id === libraryId());
  const whole = library && folder?.path === library.path;
  const librariesPath = advanced ? "/libraries?mode=advanced" : "/libraries";
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const [skipped, setSkipped] = useState<{ path: string; reason: string }[]>([]);
  const picker = useDesktopPicker("files", result => {
    if (!result.files.length && !result.skipped.length) return;
    setSkipped(result.skipped);
    if (!result.files.length) return;
    if (library && result.files.some(file => !insideLibrary(file.path, library.path))) {
      setError(outsideLibraryMessage);
      return;
    }
    const merged = mergePickedFiles(files, result.files);
    if (result.directory) rememberLastFolder(result.directory);
    onFiles(merged);
  }, Boolean(library));
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const uploadInput = useRef<HTMLInputElement>(null);
  const useFolder = (path: string) => {
    if (library && !insideLibrary(path, library.path)) {
      setError(outsideLibraryMessage);
      return;
    }
    rememberFolderTree(path);
    onFolder?.({ path, collectionName: "" });
  };
  const folders = useDesktopPicker("folder", ({ path }) => { if (path) useFolder(path); }, Boolean(library));
  const busy = disabled || uploading || picker.waiting || folders.waiting;
  const clearMessages = () => { setError(""); setSkipped([]); picker.clearError(); folders.clearError(); };
  const choose = (select: () => void) => {
    setAnchor(null);
    clearMessages();
    select();
  };
  const upload = async (event: ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (!selected.length) return;
    clearMessages();
    if (selected.length > 10000 || selected.some(file => file.size > 50 * 1024 ** 2)
      || selected.reduce((sum, file) => sum + file.size, 0) > 1024 ** 3) {
      setError("Choose up to 10,000 files, 50 MiB per file, and 1 GiB total.");
      return;
    }
    setUploading(true);
    try {
      const response = await uploadQueueFiles(selected);
      onFiles(response.uploads.map(file => ({ path: file.path, name: file.name, size_bytes: file.size_bytes })));
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setUploading(false);
    }
  };
  const local = Boolean(library && onFolder);
  const selectionError = error || picker.error || folders.error;
  const savedCount = library?.files != null && `${library.files.toLocaleString()} saved ${library.files === 1 ? "file" : "files"}`;
  return <Paper variant="outlined" sx={{ p: 2, ...(local && { borderLeft: "5px solid", borderLeftColor: library?.color }) }}><Stack spacing={1.25}>
    {advanced && <IntakeStep number={1} title="Library & files">
      {savedCount && <Typography variant="body2" color="text.secondary">· {savedCount}</Typography>}
    </IntakeStep>}
    {library && onFolder ? <>
      <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1.5}>
        <LibraryMark library={library} size={44} />
        <Box sx={{ flex: "1 1 260px", minWidth: 0, overflowWrap: "anywhere" }}>
          {!advanced && <Typography variant="body2" color="text.secondary">Current library{savedCount && " · " + savedCount}</Typography>}
          <Typography component="h2" variant="h6" fontWeight={700}>{library.name}</Typography>
          <Typography variant="body2" color="text.secondary">{library.path}</Typography>
        </Box>
        <Button component={Link} to={librariesPath} size="small">Change library</Button>
        {latestScan && <Button component={Link} size="small" to={"/browse?scan=" + encodeURIComponent(latestScan.id)}>View inventory</Button>}
        {Boolean(library.files) && <Button component={Link} size="small" to="/browse">Browse saved files</Button>}
      </Stack>
      <Divider />
    </> : !advanced && <Typography component="h2" variant="h6" fontWeight={700}>Select files</Typography>}
    <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap">
      {onFolder && library ? <>
        <Button color="secondary" variant={folder || files.length ? "outlined" : "contained"} endIcon={busy ? <CircularProgress size={16} /> : <ExpandMore />}
          aria-haspopup="menu" aria-expanded={Boolean(anchor)} disabled={busy} onClick={event => setAnchor(event.currentTarget)}>
          Choose files or folder
        </Button>
        {!folder && !files.length && <Button variant="outlined" disabled={busy}
          onClick={() => choose(() => onFolder({ path: library.path, collectionName: "" }))}>Review library files</Button>}
        {advanced && <Button size="small" component={Link} to="/queue?stage=scan">Library scans in Queue</Button>}
        <Menu anchorEl={anchor} open={Boolean(anchor)} onClose={() => setAnchor(null)}
          anchorOrigin={{ vertical: "bottom", horizontal: "left" }} transformOrigin={{ vertical: "top", horizontal: "left" }}
          slotProps={{
            list: { "aria-label": "Choose files or folder", sx: { p: .5 } },
            paper: { sx: { mt: .5, minWidth: Math.max(anchor?.offsetWidth ?? 0, 232), border: 1, borderColor: "divider",
              borderRadius: 2, boxShadow: "0 6px 20px rgba(24,51,66,.14)",
              "& .MuiMenuItem-root": { display: "grid", gridTemplateColumns: "20px 1fr", gap: 1.5, minHeight: 40, px: 1.5,
                fontSize: 14, borderRadius: 1, "&:hover": { bgcolor: "#e9f5f7" } },
              "& svg": { color: "secondary.main" } } },
          }}>
          <MenuItem onClick={() => choose(picker.choose)}><InsertDriveFileOutlined fontSize="small" />{files.length ? "Add files" : "Choose files"}</MenuItem>
          <MenuItem onClick={() => choose(folders.choose)}><FolderOutlined fontSize="small" />Choose subfolder</MenuItem>
          {advanced && <Divider />}
          {advanced && <MenuItem onClick={() => choose(folders.openBrowser)}><KeyboardOutlined fontSize="small" />Enter folder path</MenuItem>}
          {advanced && <MenuItem onClick={() => choose(() => uploadInput.current?.click())}>
            <UploadFileOutlinedIcon fontSize="small" />Upload copies
          </MenuItem>}
        </Menu>
      </> : <>
        {onFolder && <Button disabled={busy} onClick={() => choose(folders.choose)}>Choose folder</Button>}
        <Button variant="contained" disabled={busy} onClick={() => choose(picker.choose)}>Browse files</Button>
        <Button disabled={busy} startIcon={<UploadFileOutlinedIcon />} onClick={() => uploadInput.current?.click()}>Upload files</Button>
      </>}
      {(!local || advanced) && <input ref={uploadInput} hidden type="file" multiple onChange={event => void upload(event)} />}
    </Stack>
    {selectionError && <Alert severity="error" onClose={clearMessages}>{selectionError}</Alert>}
    {skipped.length > 0 && <Alert severity="warning" onClose={() => setSkipped([])}
      sx={{ "& .MuiAlert-message": { maxHeight: 110, overflow: "auto", overflowWrap: "anywhere" } }}>
      <strong>{skipped.length} skipped</strong>
      {skipped.map(item => <div key={item.path}>{item.path} — {item.reason}</div>)}
    </Alert>}
    {folder && <Stack direction={advanced ? { xs: "column", md: "row" } : "column"} spacing={1} alignItems={advanced ? { md: "center" } : undefined}>
      <ListItem component="div" disableGutters secondaryAction={
        <Button size="small" disabled={busy} onClick={() => { clearMessages(); onFolder?.(null); }}>Clear selection</Button>
      }>
        <ListItemText primary={whole ? "Entire library" : folder.path} secondary="Includes subfolders" sx={{ overflowWrap: "anywhere", pr: 12 }} />
      </ListItem>
      {(!whole || advanced || folder.collectionName) && <TextField size="small" label="New collection name (optional)" value={folder.collectionName}
        disabled={busy} fullWidth sx={{ maxWidth: 360 }} onChange={event => onFolder?.({ ...folder, collectionName: event.target.value })} />}
    </Stack>}
    {files.length > 0 && <>
      <Stack direction="row" alignItems="center" justifyContent="space-between">
        <Typography fontWeight={600}>{files.length} selected {files.length === 1 ? "file" : "files"}</Typography>
        <Button size="small" disabled={busy} onClick={() => { clearMessages(); onFiles([]); }}>Clear selection</Button>
      </Stack>
      <List dense aria-label="Selected files" sx={{ maxHeight: 220, overflow: "auto" }}>
        <ProgressiveList items={files} render={file => <ListItem key={file.path} secondaryAction={
          <Button size="small" disabled={busy} onClick={() => onFiles(files.filter(item => item.path !== file.path))}>Remove</Button>
        }>
          <ListItemText primary={file.name} secondary={file.path} sx={{ overflowWrap: "anywhere", pr: 6 }} />
        </ListItem>} />
      </List>
    </>}
    {children}
    {folders.browser && <LocationBrowser open foldersOnly folderTree initialPath={library?.path} boundaryPath={library?.path}
      onClose={folders.closeBrowser} onFolder={path => { folders.closeBrowser(); useFolder(path); }} />}
    <LocationBrowser open={picker.browser} initialPath={library?.path} boundaryPath={library?.path} selected={files} onClose={picker.closeBrowser}
      onFiles={selected => { onFiles(selected); picker.closeBrowser(); }} />
  </Stack></Paper>;
}
