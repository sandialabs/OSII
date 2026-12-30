import { Alert, Button, CircularProgress, Stack, TextField } from "@mui/material";
import FolderOutlined from "@mui/icons-material/FolderOutlined";
import { useDesktopPicker } from "./useDesktopPicker";
import { LocationBrowser } from "./LocationBrowser";

type FolderPickerProps = {
  onFolder: (path: string) => void;
  disabled?: boolean;
};

function FolderPicker({ onFolder, disabled }: FolderPickerProps) {
  const { browser, closeBrowser, choose, waiting, error, clearError } =
    useDesktopPicker("folder", ({ path }) => { if (path) onFolder(path); });
  return <>
    <Button disabled={disabled || waiting} onClick={choose}
      startIcon={waiting ? <CircularProgress size={16} color="inherit" /> : <FolderOutlined />}>Browse…</Button>
    {error && <Alert severity="warning" onClose={clearError}>{error}</Alert>}
    {browser && <LocationBrowser open foldersOnly freshStart onClose={closeBrowser}
      onFolder={path => { closeBrowser(); onFolder(path); }} />}
  </>;
}

export function FolderPathField({ label, value, onChange, disabled }: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  return <Stack direction="row" gap={1} alignItems="center">
    <TextField label={label} placeholder="Paste an absolute path" fullWidth size="small"
      disabled={disabled} value={value} onChange={event => onChange(event.target.value)} />
    <FolderPicker disabled={disabled} onFolder={onChange} />
  </Stack>;
}
