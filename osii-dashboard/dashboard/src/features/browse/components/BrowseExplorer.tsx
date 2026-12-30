import { useListState } from "../../../components/ListHistory";
import { type ReactNode } from "react";
import {
  Drawer, IconButton, Paper, Stack, Tooltip, Typography, useMediaQuery,
} from "@mui/material";
import CloseOutlined from "@mui/icons-material/CloseOutlined";
import InfoOutlined from "@mui/icons-material/InfoOutlined";
import RefreshOutlined from "@mui/icons-material/RefreshOutlined";
import { BrowseBreadcrumbs } from "./BrowseBreadcrumbs";
import { BrowseDetailsPane } from "./BrowseDetailsPane";
import { FilesToolbar, type FileView } from "./FilesToolbar";
import ArrowUpward from "@mui/icons-material/ArrowUpward";

export function BrowseExplorer({
  view, controls, path, detailsPath, libraryName, libraryControls, sourceName, onNavigate, onRefresh, children,
}: {
  view: FileView;
  controls: ReactNode;
  path: string;
  detailsPath?: string;
  libraryName?: string;
  libraryControls: ReactNode;
  sourceName: string;
  onNavigate: (path: string) => void;
  onRefresh: () => void;
  children: ReactNode;
}) {
  const [detailsOpen, setDetailsOpen] = useListState("details", false);
  const sideBySide = useMediaQuery("(min-width:1200px)");
  const details = detailsOpen && (
    <Stack spacing={1.5} sx={{ p: 2 }}>
      <Stack direction="row" alignItems="center" justifyContent="space-between" spacing={1}>
        <Typography component="h2" variant="subtitle1" fontWeight={700}>Folder Details</Typography>
        <IconButton size="small" aria-label="Close folder details" onClick={() => setDetailsOpen(false)}>
          <CloseOutlined fontSize="small" />
        </IconButton>
      </Stack>
      <BrowseDetailsPane path={detailsPath ?? path} sourceName={sourceName} displayPath={path} libraryName={libraryName} />
    </Stack>
  );
  return (
    <Stack spacing={1}>
      <FilesToolbar tree view={view}>
        <Stack direction="row" spacing={0.5} alignItems="center">{libraryControls}</Stack>
      </FilesToolbar>
      <Stack direction="row" alignItems="center" flexWrap="wrap" gap={0.75}>
        {path && <Tooltip title="Up one folder">
          <IconButton size="small" onClick={() => onNavigate(path.split("/").slice(0, -1).join("/"))}>
            <ArrowUpward fontSize="small" />
          </IconButton>
        </Tooltip>}
        {path && <BrowseBreadcrumbs path={path} libraryName={libraryName} onNavigate={onNavigate} />}
        {controls}
        <Stack direction="row">
          <Tooltip title="Refresh folder"><IconButton size="small" onClick={onRefresh}><RefreshOutlined fontSize="small" /></IconButton></Tooltip>
          <Tooltip title="Folder details">
            <IconButton size="small" aria-label="Folder details" aria-expanded={detailsOpen}
              disabled={Boolean(libraryName) && detailsPath === undefined} onClick={() => setDetailsOpen(open => !open)}>
              <InfoOutlined fontSize="small" />
            </IconButton>
          </Tooltip>
        </Stack>
      </Stack>
      <Stack direction="row" spacing={2} alignItems="flex-start">
        <Stack sx={{ flex: 1, minWidth: 0 }}>{children}</Stack>
        {sideBySide && detailsOpen && (
          <Paper component="aside" aria-label="Folder Details" variant="outlined" sx={{ width: 264, flexShrink: 0 }}>
            {details}
          </Paper>
        )}
      </Stack>
      {!sideBySide && (
        <Drawer anchor="right" open={detailsOpen} onClose={() => setDetailsOpen(false)}
          PaperProps={{ role: "dialog", "aria-label": "Folder Details", sx: { width: "min(320px, 100vw)" } }}>
          {details}
        </Drawer>
      )}
    </Stack>
  );
}
