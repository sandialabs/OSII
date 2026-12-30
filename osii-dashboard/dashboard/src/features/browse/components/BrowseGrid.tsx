import { useListState } from "../../../components/ListHistory";
import { MoreRows } from "../../../components/MoreRows";
import type { FileChoice } from "../../../components/discovery/useFileSelection";
import { useFolderPage, type FolderOptions } from "../useFolderPage";
import { ExpandMore, ChevronRight } from "@mui/icons-material";
import type { FileView } from "./FilesToolbar";
import {
  Box, Button, Checkbox, IconButton, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, Typography,
} from "@mui/material";
import FolderOutlined from "@mui/icons-material/FolderOutlined";
import DescriptionOutlined from "@mui/icons-material/DescriptionOutlined";
import type { BrowseEntry } from "../../../api/catalogBrowse";
import { useFileDisplay, useFilePreviews } from "../../../hooks/useFileDisplay";
import { defaultFileDisplay } from "../../../domain/fileDisplay";
import { FileCard, formatFileSize, formatModifiedDate } from "../../files/components/FileCard";
import { folderLabel } from "../contents";
import { FolderTile } from "./FolderTile";

type RowOptions = {
  choice?: FileChoice;
  tree?: { page: FolderOptions; expandRoot: boolean };
  showFolder?: boolean;
  view: FileView;
  onOpenFolder: (path: string) => void;
  onOpenFile: (id: string) => void;
};

function choose(options: RowOptions, entry: BrowseEntry) {
  const choice = options.choice;
  if (entry.kind !== "file" || !choice?.onToggle) return null;
  return <Checkbox size="small" checked={choice.selectedIds.has(entry.file_id)}
    inputProps={{ "aria-label": "Select " + entry.name }}
    onChange={() => choice.onToggle?.(entry.file_id)} />;
}

export function BrowseGrid({ entries, ...options }: RowOptions & { entries: BrowseEntry[] }) {
  const { view, showFolder, onOpenFolder, onOpenFile } = options;
  const { query } = useFileDisplay();
  const display = query.data?.settings ?? defaultFileDisplay;
  const previews = useFilePreviews(view === "icons" ? entries.flatMap(entry => entry.kind === "file" ? [entry.file_id] : []) : [],
    display.show_name && display.name_source === "descriptive_title");
  if (view === "icons") {
    return (
      <Box sx={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(min(170px, 100%), 1fr))", gap: 1.5 }}>
        {entries.map(entry => {
          if (entry.kind === "folder") {
            return <FolderTile key={entry.path} name={folderLabel(entry.path)} onOpen={() => onOpenFolder(entry.path)} />;
          }
          const preview = previews.items[entry.file_id];
          return <Box key={entry.file_id} position="relative">
            {options.choice?.onToggle && <Box sx={{ position: "absolute", left: 3, top: 3, bgcolor: "background.paper", zIndex: 1 }}>
              {choose(options, entry)}
            </Box>}
            <FileCard compact onOpen={onOpenFile} display={display} file={{
            fileId: entry.file_id,
            title: entry.name,
            subtitle: entry.path,
            sourceFileRelpath: entry.path,
            mime: entry.mime,
            sizeBytes: entry.size_bytes,
            modifiedAt: entry.mtime_utc,
            textPreview: preview?.text_preview,
            descriptiveTitle: preview?.descriptive_title,
            synthesisPreview: preview?.synthesis_preview ?? null,
            previewAvailable: entry.mime === "application/pdf",
            hasPreferredText: Boolean(preview?.text_preview),
            hasSynthesis: Boolean(preview?.synthesis_preview),
            hasEnrichments: false,
            supportsMarkdownRender: false,
          }} /></Box>;
        })}
      </Box>
    );
  }
  return (
    <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
      <Table size="small" aria-label="Folder contents" sx={{
        tableLayout: "fixed", bgcolor: "background.paper",
        "& th": { bgcolor: "action.hover", fontWeight: 650, py: 0.6 },
        "& td": { py: 0, fontSize: "0.8125rem" },
        "& td, & th": { px: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
        "& tbody tr:last-child td": { borderBottom: 0 },
      }}>
        <TableHead><TableRow>
          <TableCell>Name</TableCell>
          {showFolder && <TableCell sx={{ display: { xs: "none", md: "table-cell" }, width: "23%" }}>Folder</TableCell>}
          {view === "list" && <>
            <TableCell sx={{ display: { xs: "none", sm: "table-cell" }, width: "12%" }}>Type</TableCell>
            <TableCell align="right" sx={{ width: 92 }}>Size</TableCell>
            <TableCell sx={{ display: { xs: "none", sm: "table-cell" }, width: 125 }}>Modified</TableCell>
          </>}
        </TableRow></TableHead>
        <TableBody><Rows entries={entries} options={options} depth={0} /></TableBody>
      </Table>
    </TableContainer>
  );
}

function Rows({ entries, options, depth }: { entries: BrowseEntry[]; options: RowOptions; depth: number }) {
  return <>{entries.map(entry => <EntryRow key={entry.kind === "folder" ? entry.path : entry.file_id}
    entry={entry} options={options} depth={depth} />)}</>;
}

function EntryRow({ entry, options, depth }: { entry: BrowseEntry; options: RowOptions; depth: number }) {
  const { tree, view, showFolder, onOpenFolder, onOpenFile } = options;
  const isFolder = entry.kind === "folder";
  const name = isFolder ? folderLabel(entry.path) : entry.name;
  const [expanded, setExpanded] = useListState(
    isFolder ? "folder:" + entry.path : undefined, isFolder && !depth && Boolean(tree?.expandRoot),
  );
  const folder = entry.path?.split("/").slice(0, -1).join("/") || "/";
  const compact = view === "compact";
  return <>
    <TableRow hover sx={{ bgcolor: expanded ? "action.selected" : undefined }}>
      <TableCell>
        <Stack direction="row" alignItems="center" sx={{ pl: Math.min(depth * 2.5, 15) }}>
          {choose(options, entry)}
          {isFolder && tree && <IconButton size="small" aria-expanded={expanded}
            aria-label={(expanded ? "Collapse " : "Expand ") + name} onClick={() => setExpanded(!expanded)}
            sx={{ p: 0.35 }}>{expanded ? <ExpandMore fontSize="small" /> : <ChevronRight fontSize="small" />}</IconButton>}
          <Button data-list-item={isFolder ? undefined : entry.file_id} title={entry.path || name} aria-label={"Open " + entry.kind + " " + name}
            onClick={() => isFolder ? onOpenFolder(entry.path) : onOpenFile(entry.file_id)}
            sx={{ flex: 1, justifyContent: "flex-start", gap: 0.8, color: "text.primary", textTransform: "none",
              minWidth: 0, px: 0.4, py: compact ? 0.25 : 0.7, ml: tree && !isFolder ? 3.2 : 0 }}>
            {isFolder ? <FolderOutlined fontSize="small" color="warning" /> : <DescriptionOutlined fontSize="small" color="action" />}
            <Typography noWrap variant="body2" fontWeight={isFolder ? 650 : 400}>{name}</Typography>
          </Button>
        </Stack>
      </TableCell>
      {showFolder && <TableCell title={folder} sx={{ display: { xs: "none", md: "table-cell" }, color: "text.secondary" }}>{folder}</TableCell>}
      {!compact && <>
        <TableCell sx={{ display: { xs: "none", sm: "table-cell" }, color: "text.secondary" }}>
          {isFolder ? "Folder" : name.includes(".") ? name.split(".").pop()?.toUpperCase() : "File"}
        </TableCell>
        <TableCell align="right">{!isFolder && (formatFileSize(entry.size_bytes) ?? "—")}</TableCell>
        <TableCell sx={{ display: { xs: "none", sm: "table-cell" } }}>{!isFolder && (formatModifiedDate(entry.mtime_utc) ?? "—")}</TableCell>
      </>}
    </TableRow>
    {tree && expanded && <FolderChildren path={entry.path} options={options} depth={depth + 1} />}
  </>;
}

// Each open branch reads one bounded page of saved catalog entries. Closing it cancels its request.
function FolderChildren({ path, options, depth }: { path: string; options: RowOptions; depth: number }) {
  const folder = useFolderPage(path, options.tree!.page);
  return <>
    {folder.data && <Rows entries={folder.data.items} depth={depth} options={options} />}
    {(!folder.data?.items.length || folder.more) && <TableRow>
      <TableCell colSpan={options.view === "list" ? 4 : 1}>
        <Stack direction="row" alignItems="center" gap={1} sx={{ pl: Math.min(depth * 2.5, 15), minHeight: 30 }}>
          {folder.isPending ? "Loading…" : folder.isError && !folder.data ? <Button size="small" onClick={() => void folder.refetch()}>Retry loading folder</Button>
            : !folder.data?.items.length ? "No files here." : null}
          {folder.more && <MoreRows {...folder.more} />}
        </Stack>
      </TableCell>
    </TableRow>}
  </>;
}
