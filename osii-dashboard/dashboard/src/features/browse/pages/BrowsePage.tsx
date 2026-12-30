import { ProcessingOptions } from "../../../components/discovery/ProcessingOptions";
import { ListHistory, useListState } from "../../../components/ListHistory";
import { MoreRows } from "../../../components/MoreRows";
import { useFileSelection } from "../../../components/discovery/useFileSelection";
import { AskSources } from "../../../components/discovery/AskSources";
import { LibraryViews } from "../../library/components/LibraryViews";
import { type ReactNode } from "react";
import {
  Alert, Button, InputAdornment, LinearProgress, MenuItem, Stack, TextField, Typography,
} from "@mui/material";
import SearchOutlined from "@mui/icons-material/SearchOutlined";
import { useFileBrowser } from "../components/FilesToolbar";
import { useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { browseCatalog, listBrowseLibraries, type BrowseLibrary, type BrowseSort } from "../../../api/catalogBrowse";
import { listFolderScopes } from "../../../api/scopes";
import { BrowseExplorer } from "../components/BrowseExplorer";
import { BrowseGrid } from "../components/BrowseGrid";
import { BrowseLibraries, browseLibrariesKey } from "../components/BrowseLibraries";
import { normalizeFolderPath } from "../contents";
import { useFolderPage } from "../useFolderPage";

function FolderListing({ path, library, libraryControls, onNavigate, selection }: {
  selection: ReturnType<typeof useFileSelection>;
  path: string;
  library?: BrowseLibrary;
  libraryControls: ReactNode;
  onNavigate: (path: string) => void;
}) {
  const client = useQueryClient();
  const { view, openFile } = useFileBrowser("list");
  const [query, setQuery] = useListState("query", "");
  const [sort, setSort] = useListState<BrowseSort>("sort", "name-asc");
  const options = { sort, libraryId: library?.id, includeSystem: false };
  // A single wrapper is already expanded in the tree. Search and thumbnails
  // should address the visible contents, even when the wrapper name differs.
  const root = useFolderPage("", options, "", !path);
  const only = !path && !root.data?.has_more && root.data?.items.length === 1 ? root.data.items[0] : undefined;
  const wrapper = only?.kind === "folder" ? only.path : "";
  const target = wrapper && (query.trim() || view === "icons") ? wrapper : path;
  const atRoot = !target && !query.trim();
  const contents = useFolderPage(target, options, query, !atRoot && (Boolean(path) || root.isSuccess));
  const folder = atRoot || (!path && !root.isSuccess) ? root : contents;
  const entries = folder.data?.items ?? [];
  const sourcePath = library ? folder.data?.details_path : target;

  return (
    <BrowseExplorer view={view} path={path} sourceName={folder.data?.source_name ?? ""}
      detailsPath={(path ? folder : root).data?.details_path} libraryName={library?.name} libraryControls={libraryControls}
      onNavigate={onNavigate} onRefresh={() => void client.invalidateQueries({ queryKey: ["catalog-browse", library?.id ?? ""] })}
      controls={<>
          {selection.controls}
          {!selection.active && (!library || sourcePath) && <ProcessingOptions
            label={sourcePath ? "Folder · " + sourcePath : "Entire library"} folder={sourcePath || undefined} />}
          {!selection.active && sourcePath && <AskSources folderPath={sourcePath} label="Ask about this folder" />}
          <TextField size="small" label="Filter this folder" value={query}
            onChange={event => { setQuery(event.target.value); }} inputProps={{ maxLength: 256 }}
            InputProps={{ startAdornment: <InputAdornment position="start"><SearchOutlined fontSize="small" /></InputAdornment> }}
            sx={{ flex: "1 1 190px" }} />
          <TextField select size="small" label="Sort by" value={sort} sx={{ minWidth: 145 }}
            onChange={event => { setSort(event.target.value as BrowseSort); }}>
            <MenuItem value="name-asc">Name (A–Z)</MenuItem>
            <MenuItem value="name-desc">Name (Z–A)</MenuItem>
            <MenuItem value="modified-desc">Recently modified</MenuItem>
            <MenuItem value="size-desc">Largest first</MenuItem>
          </TextField>
      </>}>
      <Stack spacing={1}>
        {folder.isPending ? <LinearProgress aria-label="Loading folder contents" />
          : folder.isError && !folder.data ? <Alert severity="error" action={<Button onClick={() => void folder.refetch()}>Retry</Button>}>Could not load this folder.</Alert>
          : entries.length ? <BrowseGrid choice={selection.choice} entries={entries} view={view} onOpenFolder={onNavigate} onOpenFile={openFile}
              key={JSON.stringify([sort, target, query.trim()])}
              tree={{ page: options, expandRoot: Boolean(wrapper) && !target }} />
          : <Typography color="text.secondary" sx={{ py: 2 }}>{query.trim() ? "No matching names." : "No saved files in this folder yet."}</Typography>}
        {folder.more && <MoreRows {...folder.more} />}
      </Stack>
    </BrowseExplorer>
  );
}

export function BrowsePage() {
  return <LibraryViews><CatalogFolders /></LibraryViews>;
}

function CatalogFolders() {
  const selection = useFileSelection();
  const [params, setParams] = useSearchParams();
  const pathParam = params.get("path");
  const folderId = params.get("folder_id");
  const libraryId = params.get("library");
  const libraries = useQuery({
    queryKey: browseLibrariesKey,
    queryFn: ({ signal }) => listBrowseLibraries(signal),
  });
  const items = libraries.data?.items ?? [];
  const library = items.find(item => item.id === libraryId);
  const legacyPath = useQuery({
    queryKey: ["catalog-browse-legacy", folderId],
    enabled: libraryId === null && pathParam === null && Boolean(folderId),
    queryFn: async ({ signal }) => {
      const { scopes, source_namespace: savedSourceName } = await listFolderScopes();
      const folder = scopes.find(item => item.folder_id === folderId);
      const path = normalizeFolderPath(folder?.path ?? "");
      if (!path) return path;
      const result = await browseCatalog(path, { signal });
      // Older sidecar folder records were relative to the configured source
      // while document records can include the source folder as a prefix.
      const sourceName = savedSourceName || result.source_name;
      return result.items.length || !sourceName || path.startsWith("external/")
        ? path : sourceName + "/" + path;
    },
  });
  if (libraryId && libraries.isPending) return <LinearProgress aria-label="Loading libraries" />;
  if (legacyPath.fetchStatus !== "idle" && legacyPath.isPending) return <LinearProgress aria-label="Loading folder" />;
  const path = libraryId && !library ? "" : normalizeFolderPath(pathParam ?? legacyPath.data ?? "");
  const openFolder = (next: string) => {
    const updated = new URLSearchParams(params);
    updated.delete("folder_id");
    if (!library) updated.delete("library");
    if (next) updated.set("path", next);
    else updated.delete("path");
    setParams(updated);
  };

  const openLibrary = (id: string) => {
    const updated = new URLSearchParams(params);
    updated.delete("folder_id");
    updated.delete("path");
    if (id) updated.set("library", id);
    else updated.delete("library");
    setParams(updated);
  };

  return <Stack spacing={1}>
    {libraries.isError && <Alert severity="warning" action={<Button onClick={() => void libraries.refetch()}>Retry</Button>}>
      Could not load folder shortcuts.
    </Alert>}
    {libraryId && !library && !libraries.isError && <Alert severity="info">This folder shortcut is no longer available.</Alert>}
    <ListHistory key={JSON.stringify([library?.id, path])}>
      <FolderListing selection={selection} path={path} library={library}
        libraryControls={<BrowseLibraries items={items} selected={library} onSelect={openLibrary} />}
        onNavigate={openFolder} />
    </ListHistory>
  </Stack>;
}
