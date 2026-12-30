import { ProcessingOptions } from "../../../components/discovery/ProcessingOptions";
import { ListHistory, useListState } from "../../../components/ListHistory";
import { useFileSelection } from "../../../components/discovery/useFileSelection";
import { AskSources } from "../../../components/discovery/AskSources";
import { FilesToolbar, useFileBrowser } from "../../browse/components/FilesToolbar";
import { LibraryViews } from "../../library/components/LibraryViews";
import { BrowseGrid } from "../../browse/components/BrowseGrid";
import { Button, Paper, Stack, Typography } from "@mui/material";
import { Link } from "react-router-dom";
import { useMemo, useState } from "react";

import { filesNeedingAttention } from "../../../domain/processingRun";
import { ReviewRunFiles } from "../../queue/components/ReviewRunFiles";

import { useScopeSummaries } from "../../../hooks/useScopeSummaries";
import { toFileCardModel } from "../../../domain/files";
import { useFileDisplay } from "../../../hooks/useFileDisplay";
import { FileGrid } from "../../files/components/FileGrid";
import { QUEUE_ACTIVITY_PATH } from "../../../utils/routes";
import { MetadataSearchDrawer } from "../components/MetadataSearchDrawer";
import { emptyFileFilters, fileFormat, filterFiles } from "../../../domain/fileFilters";

export function FilesPage() {
  return <LibraryViews><ListHistory><FlatFiles /></ListHistory></LibraryViews>;
}

function FlatFiles() {
  const selection = useFileSelection();
  const [searchOpen, setSearchOpen] = useState(false);
  const [filters, setFilters] = useListState("metadata", emptyFileFilters);
  const { data, isLoading, isError, error, processingRuns: runs } = useScopeSummaries({
    scope_type: "root",
  });

  const failed = useMemo(() => filesNeedingAttention(runs.data?.runs ?? []), [runs.data]);
  const files = useMemo(() => (data?.summaries ?? []).map(toFileCardModel), [data]);
  const result = useMemo(() => filterFiles(files, filters), [files, filters]);
  const formats = [...new Set(files.map(fileFormat))].sort();
  const { query: display } = useFileDisplay();
  const { view, openFile } = useFileBrowser(display.data?.settings.view === "list" ? "list" : "icons");
  const filtered = Object.keys(emptyFileFilters).some(key => filters[key as keyof typeof filters] !== emptyFileFilters[key as keyof typeof filters]);
  const fileCount = files.length.toLocaleString();
  const count = filtered ? `${result.files.length.toLocaleString()} of ${fileCount}` : fileCount;

  return (
    <Stack spacing={1}>
      <FilesToolbar view={view}>
        {selection.controls}
        {!selection.active && (filtered ? <ProcessingOptions fileIds={result.files.map(file => file.fileId)}
          label={result.files.length.toLocaleString() + " matching files"} /> : <ProcessingOptions />)}
        {!selection.active && filtered && result.files.length > 0 &&
          <AskSources label="Ask about matching files" fileIds={result.files.map(file => file.fileId)} />}
        {data && (
          <Typography role="status" variant="body2" color="text.secondary">
            {count} {files.length === 1 ? "file" : "files"}
          </Typography>
        )}
        <Button size="small" variant={filtered ? "contained" : "outlined"} onClick={() => setSearchOpen(true)}>
          Search metadata
        </Button>
        {filtered && <Button size="small" onClick={() => setFilters({ ...emptyFileFilters })}>Clear filters</Button>}
      </FilesToolbar>
      {data && (files.length > 0 || failed.length > 0 || runs.data?.runs.some(run => run.status === "error")) && (
        <Paper component="section" aria-label="Library health" variant="outlined" sx={{ px: 1.5, py: 0.75 }}>
          <Stack direction="row" gap={1.5} alignItems="center" flexWrap="wrap">
            <Typography component="h2" variant="body2" fontWeight={700}>Library health</Typography>
            <Typography variant="body2" color="text.secondary">
              Text {files.filter(file => file.hasPreferredText).length.toLocaleString()}/{fileCount}
              {" · "}Summaries {files.filter(file => file.hasSynthesis).length.toLocaleString()}/{fileCount}
            </Typography>
            {failed.length > 0
              ? <Typography variant="body2" color="warning.main">{failed.length.toLocaleString()} {failed.length === 1 ? "file needs" : "files need"} attention</Typography>
              : runs.isError ? <Typography variant="body2" color="text.secondary">Queue status unavailable</Typography> : null}
            <ReviewRunFiles items={failed} />
            <Button size="small" component={Link} to={QUEUE_ACTIVITY_PATH}>Queue</Button>
          </Stack>
        </Paper>
      )}

      <FileGrid {...selection.choice}
        layout={view === "icons" ? "thumbnails" : rows => <BrowseGrid choice={selection.choice} showFolder entries={rows.map(file => ({
          kind: "file", file_id: file.fileId, name: file.title, path: file.subtitle,
          mime: file.mime, size_bytes: file.sizeBytes, mtime_utc: file.modifiedAt,
        }))} view={view} onOpenFolder={() => {}} onOpenFile={openFile} />}
        files={result.files}
        isLoading={isLoading}
        isError={isError}
        error={error}
        emptyMessage={result.error || (filtered ? "No files match these metadata filters." : "No files yet.")}
        onOpen={openFile}
      />
      <MetadataSearchDrawer open={searchOpen} onClose={() => setSearchOpen(false)} filters={filters} onChange={setFilters} formats={formats} count={result.files.length} error={result.error} />
    </Stack>
  );
}
