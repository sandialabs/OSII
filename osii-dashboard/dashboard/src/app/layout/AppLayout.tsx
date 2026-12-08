import { Outlet, useMatch } from "react-router-dom";
import { QUEUE_ACTIVITY_PATH } from "../../utils/routes";
import { SidebarNav } from "./SidebarNav";
import { WorkbenchLayout } from "./WorkbenchLayout";

export function AppLayout() {
  const queue = useMatch(QUEUE_ACTIVITY_PATH);
  return (
    <WorkbenchLayout navigation={<SidebarNav />} fitViewport={Boolean(queue)}>
      <Outlet />
    </WorkbenchLayout>
  );
}
