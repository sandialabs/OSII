import { libraryId } from "../../api/librarySession";
import { useWorkbenchAvailability } from "../../hooks/useWorkbenchHome";
import { useLocation, useNavigate } from "react-router-dom";
import { workbenchTools } from "../tools";
import { WorkbenchNavigation } from "./WorkbenchLayout";
import type { WorkspaceId } from "../../features/desktop/workspaces";

const priorities = {
  legacy: ["ocr", "browse", "queue"],
  inventory: ["inventory", "browse", "files"],
  business: ["dashboard-builder", "collections", "search", "research"],
};

export function SidebarNav({ workspace }: { workspace?: WorkspaceId }) {
  const navigate = useNavigate();
  const availability = useWorkbenchAvailability();
  const { pathname } = useLocation();
  const current = workbenchTools.find(tool => pathname === tool.path)
    ?? workbenchTools.find(tool => tool.path !== "/" && pathname.startsWith(tool.path + "/"));
  const items = workbenchTools.filter(tool => tool.navigation !== false
    && (tool.id !== "libraries" || (Boolean(libraryId()) && !workspace))
    && (tool.id !== "inventory" || Boolean(workspace)));
  const preferred = workspace ? priorities[workspace] : [];
  const rank = (id: string) => preferred.includes(id) ? preferred.indexOf(id) : preferred.length;
  return (
    <WorkbenchNavigation
      availability={availability}
      items={items.sort((a, b) => rank(a.id) - rank(b.id))}
      selected={pathname.startsWith("/intake/runs/") ? "queue"
        : pathname.startsWith("/admin/processing-flows/") ? "intake"
        : pathname.startsWith("/admin/processors/") ? "services"
        : current?.id === "create-wiki" ? "wiki"
        : current?.navigation === false && current.group === "tools" ? "tools" : current?.id ?? "home"}
      onNavigate={(id) => {
        const tool = workbenchTools.find((item) => item.id === id);
        if (tool) navigate(tool.id === "intake" && workspace === "legacy" ? "/intake/advanced?flow=standalone-legacy"
          : tool.id === "intake" && workspace === "business" ? "/intake/advanced" : tool.path);
      }}
    />
  );
}
