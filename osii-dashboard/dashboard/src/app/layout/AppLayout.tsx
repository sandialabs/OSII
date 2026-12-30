import { useEffect, useState } from "react";
import { Link, Outlet, useMatch, useNavigate } from "react-router-dom";
import { Alert, Button, LinearProgress, MenuItem, Stack, TextField, Typography } from "@mui/material";
import { DesktopWelcomeTour } from "../../features/desktop/DesktopWelcomeTour";
import { desktop, workspaceNames, type WorkspaceId, type WorkspaceInfo } from "../../features/desktop/workspaces";
import { buildFileRoute } from "../../utils/routes";
import { LibraryMark } from "../../features/library/LibraryStyle";
import { useQuery } from "@tanstack/react-query";
import { librariesKey, listLibraries, switchEvent } from "../../api/libraries";
import { libraryId } from "../../api/librarySession";
import { QueueActivityIndicator } from "../../features/queue/components/QueueActivityIndicator";
import { QUEUE_ACTIVITY_PATH } from "../../utils/routes";
import { SidebarNav } from "./SidebarNav";
import { WorkbenchLayout } from "./WorkbenchLayout";

export function AppLayout() {
  const queue = useMatch(QUEUE_ACTIVITY_PATH);
  const navigate = useNavigate();
  const [workspace, setWorkspace] = useState<WorkspaceInfo>();
  const [desktopError, setDesktopError] = useState("");
  const [openingLibrary, setOpeningLibrary] = useState(false);
  const [tourOpen, setTourOpen] = useState(false);

  useEffect(() => {
    void desktop?.workspaceInfo?.().then(setWorkspace).catch((error: Error) => setDesktopError(error.message));
  }, []);
  useEffect(() => {
    if (!desktop?.welcomeTourPending) return;
    let mounted = true;
    void desktop.welcomeTourPending().then(pending => {
      if (mounted && pending) setTourOpen(true);
    }).catch(() => { /* The tour is optional if desktop preferences are unavailable. */ });
    return () => { mounted = false; };
  }, [desktop]);

  const replayWelcomeTour = desktop?.welcomeTourPending ? () => setTourOpen(true) : null;
  const closeTour = () => {
    setTourOpen(false);
    void desktop?.dismissWelcomeTour?.().catch(() => { /* Keep the dashboard usable. */ });
  };
  async function changeWorkspace(id: WorkspaceId) {
    setDesktopError("");
    try {
      const info = await desktop?.switchWorkspace?.(id);
      if (info) { setWorkspace(info); navigate(info.route); }
    } catch (error) { setDesktopError((error as Error).message); }
  }
  async function openLibrary(action?: () => Promise<unknown>) {
    setDesktopError("");
    setOpeningLibrary(true);
    try { await action?.(); }
    catch (error) { setDesktopError((error as Error).message); }
    finally { setOpeningLibrary(false); }
  }

  const libraries = useQuery({ queryKey: librariesKey, queryFn: listLibraries, staleTime: Infinity, retry: 1 });
  useEffect(() => {
    function changed(event: StorageEvent) {
      if (event.key === switchEvent && event.newValue !== libraryId()) window.location.replace("/");
    }
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, []);
  if (libraries.isPending) return <LinearProgress aria-label="Opening library" />;
  if (libraries.isError && !libraries.data) return <Alert severity="error"
    action={<Button onClick={() => void libraries.refetch()}>Retry</Button>}>{libraries.error.message}</Alert>;
  const active = libraries.data?.items.find(item => item.id === libraries.data?.active);
  return (
    <WorkbenchLayout navigation={<SidebarNav workspace={workspace?.workspace} />} fitViewport={Boolean(queue)}
      actions={!desktop && active && <Button component={Link} to="/libraries" startIcon={<LibraryMark library={active} size={28} />}
        title="Switch library" sx={{ maxWidth: { xs: 145, sm: 300 }, textTransform: "none", bgcolor: "white", color: "#17364a",
          borderLeft: "5px solid", borderLeftColor: active.color, px: 1.5, py: .5, "&:hover": { bgcolor: "#eef6fa" } }}>
        <Typography noWrap variant="body2" fontWeight={700}>{active.name}</Typography>
      </Button>}>
      {workspace && <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center" sx={{ mb: 1.5 }}>
        <TextField select size="small" label="Workspace" value={workspace.workspace} disabled={openingLibrary || workspace.inventoryOnly}
          onChange={event => void changeWorkspace(event.target.value as WorkspaceId)}>
          {Object.entries(workspaceNames).map(([id, label]) => <MenuItem key={id} value={id}>{label}</MenuItem>)}
        </TextField>
        <Typography variant="body2" color="text.secondary" sx={{ mr: "auto" }}>{workspace.library}</Typography>
        {workspace.example
          ? <Button component={Link} size="small" color="secondary" to={buildFileRoute({fileId: workspace.example.document})}>Open example PDF</Button>
          : <Button size="small" color="secondary" disabled={openingLibrary} onClick={() => void openLibrary(desktop?.openExample)}>Open example</Button>}
        <Button variant="outlined" size="small" color="secondary" disabled={openingLibrary}
          onClick={() => void openLibrary(desktop?.chooseLibrary)}>Open my library</Button>
      </Stack>}
      {desktopError && <Alert severity="error" sx={{ mb: 1 }}>{desktopError}</Alert>}
      <Outlet context={replayWelcomeTour} />
      {tourOpen && <DesktopWelcomeTour onClose={closeTour} />}
      {!queue && <QueueActivityIndicator floating />}
    </WorkbenchLayout>
  );
}
