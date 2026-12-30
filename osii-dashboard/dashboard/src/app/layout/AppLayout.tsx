import { useEffect } from "react";
import { Link, Outlet, useMatch } from "react-router-dom";
import { Alert, Button, LinearProgress, Typography } from "@mui/material";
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
    <WorkbenchLayout navigation={<SidebarNav />} fitViewport={Boolean(queue)}
      actions={active && <Button component={Link} to="/libraries" startIcon={<LibraryMark library={active} size={28} />}
        title="Switch library" sx={{ maxWidth: { xs: 145, sm: 300 }, textTransform: "none", bgcolor: "white", color: "#17364a",
          borderLeft: "5px solid", borderLeftColor: active.color, px: 1.5, py: .5, "&:hover": { bgcolor: "#eef6fa" } }}>
        <Typography noWrap variant="body2" fontWeight={700}>{active.name}</Typography>
      </Button>}>
      <Outlet />
      {!queue && <QueueActivityIndicator floating />}
    </WorkbenchLayout>
  );
}
