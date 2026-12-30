import { useListState } from "../../../components/ListHistory";
import { MoreRows } from "../../../components/MoreRows";
import type { ReactNode } from "react";
// src/features/files/components/FileGrid.tsx
import {
  Alert,
  Box,
  Checkbox,
  Button,
  CircularProgress,
  MenuItem,
  Stack,
  TextField,
  Typography, ToggleButton, ToggleButtonGroup, Tooltip,
} from "@mui/material";
import { GridViewOutlined, ViewListOutlined } from "@mui/icons-material";
import SearchOutlinedIcon from "@mui/icons-material/SearchOutlined";
import { useMemo } from "react";

import type { FileCardModel } from "../../../domain/files";
import { FileCard } from "./FileCard";
import { useFileDisplay, useFilePreviews } from "../../../hooks/useFileDisplay";
import { defaultFileDisplay, type FileDisplay } from "../../../domain/fileDisplay";

const FILES_PER_PAGE = 48;

type FileSort =
  | "name-asc"
  | "name-desc"
  | "modified-desc"
  | "modified-asc"
  | "size-desc"
  | "size-asc";

const SORT_OPTIONS: Array<{ value: FileSort; label: string }> = [
  { value: "name-asc", label: "Name (A–Z)" },
  { value: "name-desc", label: "Name (Z–A)" },
  { value: "modified-desc", label: "Modified latest" },
  { value: "modified-asc", label: "Modified earliest" },
  { value: "size-desc", label: "Largest first" },
  { value: "size-asc", label: "Smallest first" },
];

function compareText(left: string, right: string) {
  return left.localeCompare(right, undefined, {
    numeric: true,
    sensitivity: "base",
  });
}

function timestamp(value: string | null) {
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? null : parsed;
}

function compareOptionalNumbers(
  left: number | null,
  right: number | null,
  direction: "asc" | "desc",
) {
  if (left === null && right === null) return 0;
  if (left === null) return 1;
  if (right === null) return -1;
  return direction === "asc" ? left - right : right - left;
}

function compareFiles(left: FileCardModel, right: FileCardModel, sort: FileSort) {
  let result = 0;
  if (sort === "name-asc" || sort === "name-desc") {
    result = compareText(left.title, right.title);
    if (sort === "name-desc") result *= -1;
  } else if (sort === "modified-desc" || sort === "modified-asc") {
    result = compareOptionalNumbers(
      timestamp(left.modifiedAt),
      timestamp(right.modifiedAt),
      sort === "modified-asc" ? "asc" : "desc",
    );
  } else {
    result = compareOptionalNumbers(
      left.sizeBytes,
      right.sizeBytes,
      sort === "size-asc" ? "asc" : "desc",
    );
  }

  return result || compareText(left.title, right.title) || compareText(left.fileId, right.fileId);
}

type FileGridProps = {
  toolbarActions?: ReactNode;
  fileAction?: (file: FileCardModel) => ReactNode;
  layout?: "thumbnails" | ((files: FileCardModel[]) => ReactNode);
  files: FileCardModel[];
  title?: string;
  subtitle?: string;
  isLoading?: boolean;
  isError?: boolean;
  error?: unknown;
  emptyMessage?: string;
  onOpen: (fileId: string) => void;
  selectedIds?: ReadonlySet<string>;
  onToggle?: (fileId: string) => void;
};

export function FileGrid({
  files,
  toolbarActions,
  fileAction,
  layout,
  title,
  subtitle,
  isLoading = false,
  isError = false,
  error,
  emptyMessage = "No files found.",
  onOpen,
  selectedIds,
  onToggle,
}: FileGridProps) {
  const { query: displayQuery } = useFileDisplay();
  const display = displayQuery.data?.settings ?? defaultFileDisplay;
  const [viewOverride, setViewOverride] = useListState<FileDisplay["view"] | null>("layout", null);
  const view = layout ? "thumbnails" : viewOverride ?? display.view;
  const [visibleCount, setVisibleCount] = useListState("visible", FILES_PER_PAGE);
  const [query, setQuery] = useListState("query", "");
  const [sort, setSort] = useListState<FileSort>("sort", "name-asc");
  const filteredFiles = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase();
    const matchingFiles = normalizedQuery
      ? files.filter((file) =>
          [file.title, file.subtitle, file.mime ?? ""].some((value) =>
            value.toLocaleLowerCase().includes(normalizedQuery),
          ),
        )
      : files;

    return [...matchingFiles].sort((left, right) => compareFiles(left, right, sort));
  }, [files, query, sort]);
  const visibleFiles = useMemo(
    () => filteredFiles.slice(0, visibleCount),
    [filteredFiles, visibleCount],
  );

  const previews = useFilePreviews(typeof layout === "function" ? [] : visibleFiles.map(file => file.fileId),
    display.show_name && display.name_source === "descriptive_title");

  if (isLoading) {
    return (
      <Stack direction="row" spacing={2} alignItems="center">
        <CircularProgress size={24} />
        <Typography>Loading files…</Typography>
      </Stack>
    );
  }

  if (isError) {
    return (
      <Alert severity="error">
        Failed to load files.
        {error instanceof Error ? ` ${error.message}` : ""}
      </Alert>
    );
  }

  return (
    <Stack spacing={1.5}>
      {title || subtitle ? (
        <Stack spacing={0.25}>
          {title ? (
            <Typography variant="subtitle1" fontWeight={600}>
              {title}
            </Typography>
          ) : null}
          {subtitle ? (
            <Typography variant="caption" color="text.secondary">
              {subtitle}
            </Typography>
          ) : null}
        </Stack>
      ) : null}

      {files.length > 0 || toolbarActions ? (
        <Stack
          direction="row"
          gap={1}
          flexWrap="wrap"
          alignItems="center"
          sx={{ "& .MuiButton-root": { textTransform: "none" } }}
        >
          <TextField
            size="small"
            value={query}
            onChange={(event) => { setQuery(event.target.value); setVisibleCount(FILES_PER_PAGE); }}
            placeholder="Filter by filename, path, or file type"
            inputProps={{ "aria-label": "Filter files" }}
            InputProps={{
              startAdornment: <SearchOutlinedIcon fontSize="small" sx={{ mr: 1, color: "text.secondary" }} />,
            }}
            sx={{ flex: "1 1 240px", minWidth: 0 }}
          />
          <TextField
            select
            size="small"
            label="Sort files"
            value={sort}
            onChange={(event) => { setSort(event.target.value as FileSort); setVisibleCount(FILES_PER_PAGE); }}
            sx={{ width: { xs: 155, sm: 200 }, maxWidth: "100%" }}
          >
            {SORT_OPTIONS.map((option) => (
              <MenuItem key={option.value} value={option.value}>
                {option.label}
              </MenuItem>
            ))}
          </TextField>
          {!layout && <ToggleButtonGroup exclusive size="small" value={view} aria-label="Files layout"
            onChange={(_, value) => { if (value) setViewOverride(value); }}>
            <Tooltip title="Thumbnails"><ToggleButton value="thumbnails" aria-label="Thumbnails"><GridViewOutlined fontSize="small" /></ToggleButton></Tooltip>
            <Tooltip title="List"><ToggleButton value="list" aria-label="List"><ViewListOutlined fontSize="small" /></ToggleButton></Tooltip>
          </ToggleButtonGroup>}
          {toolbarActions}
        </Stack>
      ) : null}

      {previews.failed&&<Typography variant="caption" color="text.secondary">Some text previews could not be loaded.</Typography>}
      {files.length === 0 ? (
        <Typography color="text.secondary">{emptyMessage}</Typography>
      ) : filteredFiles.length === 0 ? (
        <Stack direction={{ xs: "column", sm: "row" }} spacing={1} alignItems={{ sm: "center" }}>
          <Typography color="text.secondary">No files match “{query.trim()}”.</Typography>
          <Button size="small" onClick={() => { setQuery(""); setVisibleCount(FILES_PER_PAGE); }}>Clear filter</Button>
        </Stack>
      ) : (
        <Stack spacing={1}>
          {query.trim() ? (
            <Typography variant="caption" color="text.secondary">
              {filteredFiles.length} of {files.length} files match
            </Typography>
          ) : null}
          {typeof layout === "function" ? layout(visibleFiles) : <Box sx={{
            display: "grid", gap: view === "list" ? 0.5 : 1.5,
            gridTemplateColumns: view === "list" ? "minmax(0, 1fr)" : "repeat(auto-fill, minmax(min(170px, 100%), 1fr))",
          }}>
            {visibleFiles.map((file) => {
              const preview = previews.items[file.fileId];
              return (
                <Box key={file.fileId} sx={{
                  position: "relative", pl: view === "list" && onToggle ? 5 : 0, pr: view === "list" && fileAction ? 5 : 0,
                  "@media (hover: hover)": {
                    "& .file-action": { opacity: 0 },
                    "&:hover .file-action, &:focus-within .file-action": { opacity: 1 },
                  },
                }}>
                  {onToggle && <Checkbox checked={selectedIds?.has(file.fileId) ?? false} onChange={() => onToggle(file.fileId)}
                    inputProps={{ "aria-label": `Select ${file.title}` }} sx={{ position: "absolute", top: 4, left: 4, zIndex: 1, bgcolor: "background.paper", borderRadius: 1 }} />}
                  <FileCard file={{ ...file, textPreview: preview?.text_preview,
                    synthesisPreview: preview?.synthesis_preview || file.synthesisPreview,
                    descriptiveTitle: preview?.descriptive_title }} onOpen={onOpen} display={display} list={view === "list"} />
                  {fileAction && <Box className="file-action" sx={{
                    position: "absolute", top: 4, right: 4, bgcolor: "background.paper", borderRadius: 1,
                  }}>{fileAction(file)}</Box>}
                </Box>
              );
            })}
          </Box>}
        </Stack>
      )}

      {filteredFiles.length > FILES_PER_PAGE ? (
        <Stack direction={{ xs: "column", sm: "row" }} spacing={1} alignItems={{ sm: "center" }}>
          <Typography variant="caption" color="text.secondary">
            Showing {Math.min(visibleCount, filteredFiles.length)} of {filteredFiles.length} matching files
          </Typography>
          {visibleCount < filteredFiles.length ? (
            <MoreRows cursor={visibleCount} load={() => setVisibleCount((count) => count + FILES_PER_PAGE)}>Load {Math.min(FILES_PER_PAGE, filteredFiles.length - visibleCount)} more</MoreRows>
          ) : null}
        </Stack>
      ) : null}
    </Stack>
  );
}
