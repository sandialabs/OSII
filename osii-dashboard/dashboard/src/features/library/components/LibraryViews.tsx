import { LibrarySourcePicker } from "../../../components/discovery/SourcePicker";
import { useRecentView } from "../../../components/discovery/ToolHistory";
import { AskSources } from "../../../components/discovery/AskSources";
import { recordLink } from "../../admin/recordLinks";
import { type ReactNode, useEffect } from "react";
import { Alert, Button, LinearProgress, MenuItem, Stack, TextField, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import { Link, useSearchParams } from "react-router-dom";
import { useWorkbenchHome } from "../../../hooks/useWorkbenchHome";
import { buildRunRoute } from "../../../utils/routes";
import { ScanInventory } from "../../queue/components/ScanInventory";
import { processingStatus } from "../../../domain/processingRun";

export function LibraryViews({ children, analyze = false, header }: {
  children: ReactNode; analyze?: boolean; header?: (picker: ReactNode) => ReactNode;
}) {
  const [params, setParams] = useSearchParams();
  const home = useWorkbenchHome();
  const scans = home.data?.scans ?? [];
  const selected = params.get("scan");
  const showScan = selected ? selected !== "processed" :
    !home.data?.documents && !params.has("path") && !params.has("folder_id") && !params.has("library");
  const scan = scans.find(row => row.id === selected) ?? scans[0];
  useRecentView("overview", analyze && home.data && (!showScan || !scan || !selected || selected === scan.id) ? {
    title: showScan && scan ? "Scan · " + new Date(scan.created_at).toLocaleString() : "Processed library",
    to: "/library-overview?scan=" + (showScan && scan ? scan.id : "processed"),
  } : undefined);
  const change = (id: string) => {
    const search = new URLSearchParams(params);
    search.set("scan", id);
    setParams(search);
  };
  // Keep a selection attached to the same snapshot when Home refreshes.
  useEffect(() => {
    if (scan && showScan && !selected) {
      const next = new URLSearchParams(params);
      next.set("scan", scan.id);
      setParams(next, { replace: true });
    }
  }, [params, scan, selected, setParams, showScan]);
  if (home.isPending && showScan) return <LinearProgress />;
  if (showScan && selected && selected !== scan?.id) {
    return <Alert severity="info" action={<Button onClick={() => change(scan?.id ?? "processed")}>
      {scan ? "Latest scan" : "Processed files"}
    </Button>}>This snapshot is outside the recent list. Open its run in Queue to inspect it.</Alert>;
  }
  if (header) return <Stack spacing={1.25}>
    {header(scan && <>
      <LibrarySourcePicker scans={scans} scan={showScan ? scan.id : undefined} onChange={id => change(id ?? "processed")} />
      {showScan && <Button size="small" component={Link} to={buildRunRoute(scan.id)}>View run</Button>}
    </>)}
    {showScan && scan ? <ScanInventory key={scan.id} run={scan} analyze={analyze} /> : children}
  </Stack>;
  if (!scan) return <>{children}</>;
  return <Stack spacing={1.25}>
    <Stack direction="row" alignItems="center" flexWrap="wrap" gap={1}>
      {showScan && !analyze && <Typography component="h1" variant="h6" fontWeight={700}>Files</Typography>}
      <ToggleButtonGroup exclusive size="small" value={showScan ? "scan" : "processed"}
        aria-label="Library contents" onChange={(_, next) => next && change(next === "scan" ? scan.id : "processed")}
        sx={{ "& button": { textTransform: "none", py: 0.4 } }}>
        <ToggleButton value="scan">Scanned files</ToggleButton>
        <ToggleButton value="processed">Processed files · {home.data?.documents.toLocaleString()}</ToggleButton>
      </ToggleButtonGroup>
      {showScan && <>
        <TextField select size="small" label="Snapshot" value={scan.id} onChange={event => change(event.target.value)}>
          {scans.map(row => <MenuItem key={row.id} value={row.id}>
            {new Date(row.created_at).toLocaleString()} · {processingStatus(row.status)}
          </MenuItem>)}
        </TextField>
        <AskSources scan={scan.id} label="Ask about this scan" />
        <Button size="small" component={Link} to={buildRunRoute(scan.id)}>View run</Button>
        <Button size="small" component={Link} to={recordLink("files", {}, scan.id)}>Data Viewer</Button>
      </>}
    </Stack>
    {showScan ? <ScanInventory key={scan.id} run={scan} analyze={analyze} /> : children}
  </Stack>;
}
