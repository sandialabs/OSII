import { viewerPath } from "../features/admin/recordLinks";
import { lazy, type ComponentType } from "react";
import LibraryBooksOutlined from "@mui/icons-material/LibraryBooksOutlined";
import MonitorHeartOutlined from "@mui/icons-material/MonitorHeartOutlined";
import MoveToInboxOutlined from "@mui/icons-material/MoveToInboxOutlined";
import BuildOutlined from "@mui/icons-material/BuildOutlined";
import AutoStoriesOutlined from "@mui/icons-material/AutoStoriesOutlined";
import ManageSearchOutlined from "@mui/icons-material/ManageSearchOutlined";
import StorageOutlined from "@mui/icons-material/StorageOutlined";
import ViewListOutlined from "@mui/icons-material/ViewListOutlined";
import DashboardCustomizeOutlined from "@mui/icons-material/DashboardCustomizeOutlined";
import FolderOutlined from "@mui/icons-material/FolderOutlined";
import { DASHBOARD_BUILDER_PATH } from "../domain/workbench";
import { CREATE_WIKI_PATH, QUEUE_ACTIVITY_PATH, READ_FILES_PATH, SEARCH_INDEX_PATH, SUGGEST_METADATA_PATH, SUMMARIZE_FILE_PATH } from "../utils/routes";
import { sharedNavigation } from "./layout/workbenchNavigation";
import type { NavigationItem } from "./layout/WorkbenchLayout";
export type WorkbenchTool = NavigationItem & { path: string; Page: ComponentType; navigation?: boolean };
const pages: Record<string, ComponentType> = {
  home: lazy(() => import("../features/home/pages/HomePage").then(m => ({ default: m.HomePage }))),
  files: lazy(() => import("../features/home/pages/FilesPage").then(m => ({ default: m.FilesPage }))),
  browse: lazy(() => import("../features/browse/pages/BrowsePage").then(m => ({ default: m.BrowsePage }))),
  ask: lazy(() => import("../features/ask/AskPage")),
  search: lazy(() => import("../features/search/pages/SearchPage").then(m => ({ default: m.SearchPage }))),
  chat: lazy(() => import("../features/chat/pages/ChatPage").then(m => ({ default: m.ChatPage }))),
  "create-collections": lazy(() => import("../features/collections/pages/CreateCollectionsPage").then(m => ({ default: m.CreateCollectionsPage }))),
  collections: lazy(() => import("../features/collections/pages/CollectionsPage").then(m => ({ default: m.CollectionsPage }))),
  research: lazy(() => import("../features/research/ResearchPage").then(m => ({ default: m.ResearchPage }))),
  wiki: lazy(() => import("../features/files/pages/ReadWikisPage").then(m => ({ default: m.ReadWikisPage }))),
  overview: lazy(() => import("../features/library/pages/LibraryOverviewPage").then(m => ({ default: m.LibraryOverviewPage }))),
  ocr: lazy(() => import("../features/ocr/OcrWorkbenchPage").then(m => ({ default: m.OcrWorkbenchPage }))),
  topics: lazy(() => import("../features/topics/pages/TopicExplorerPage").then(m => ({ default: m.TopicExplorerPage }))),
};
export const workbenchTools: readonly WorkbenchTool[] = [
  ...sharedNavigation.map(item => ({ ...item, Page: pages[item.id] })),
  { id: "inventory", path: "/inventory", label: "Inventory", group: "documents", icon: FolderOutlined,
    Page: lazy(() => import("../features/desktop/CollectionInventoryPage").then(m => ({ default: m.CollectionInventoryPage }))) },
  { id: "libraries", path: "/libraries", label: "Libraries", group: "start", icon: LibraryBooksOutlined,
    Page: lazy(() => import("../features/library/pages/LibrariesPage")) },
  { id: "intake", path: "/intake", label: "Intake & Setup", group: "start", icon: MoveToInboxOutlined,
    Page: lazy(() => import("../features/queue/pages/QueuePage").then(m => ({ default: m.QueuePage }))) },
  { id: "services", path: "/services", label: "Services", group: "start", icon: MonitorHeartOutlined,
    Page: lazy(() => import("../features/admin/pages/ServicesPage")) },
  { id: "queue", path: QUEUE_ACTIVITY_PATH, label: "Queue", group: "start", icon: ViewListOutlined,
    Page: lazy(() => import("../features/queue/pages/QueueActivityPage").then(m => ({ default: m.QueueActivityPage }))) },
  { id: "data-viewer", path: viewerPath, label: "Data Viewer", group: "start", icon: StorageOutlined,
    Page: lazy(() => import("../features/admin/pages/DataViewerPage").then(m => ({ default: m.DataViewerPage }))) },
  { id: "tools", path: "/tools", label: "Toolbox", group: "tools", icon: BuildOutlined,
    Page: lazy(() => import("../features/files/pages/ToolsPage").then(m => ({ default: m.ToolsPage }))) },
  { id: "dashboard-builder", path: DASHBOARD_BUILDER_PATH, label: "Build a Dashboard", group: "tools", icon: DashboardCustomizeOutlined,
    Page: lazy(() => import("../features/dashboardBuilder/DashboardBuilderPage").then(m => ({ default: m.DashboardBuilderPage }))) },
  { id: "create-wiki", path: CREATE_WIKI_PATH, label: "Create a wiki", group: "tools", icon: AutoStoriesOutlined, navigation: false,
    Page: lazy(() => import("../features/files/pages/ProcessPages").then(m => ({ default: m.CreateWikiPage }))) },
  { id: "read-files", path: READ_FILES_PATH, label: "Read files", group: "tools", icon: BuildOutlined, navigation: false,
    Page: lazy(() => import("../features/files/pages/ProcessPages").then(m => ({ default: m.ReadFilesPage }))) },
  { id: "summarize-file", path: SUMMARIZE_FILE_PATH, label: "Create a summary", group: "tools", icon: BuildOutlined, navigation: false,
    Page: lazy(() => import("../features/files/pages/ProcessPages").then(m => ({ default: m.SummarizeFilePage }))) },
  { id: "suggest-metadata", path: SUGGEST_METADATA_PATH, label: "Suggest metadata", group: "tools", icon: BuildOutlined, navigation: false,
    Page: lazy(() => import("../features/files/pages/ProcessPages").then(m => ({ default: m.SuggestMetadataPage }))) },
  { id: "search-index", path: SEARCH_INDEX_PATH, label: "Search index", group: "tools", icon: ManageSearchOutlined, navigation: false,
    Page: lazy(() => import("../features/library/pages/SearchIndexPage").then(m => ({ default: m.SearchIndexPage }))) },
  { id: "database", path: "/admin/database", label: "Database explorer", group: "tools", icon: BuildOutlined, navigation: false,
    Page: lazy(() => import("../features/admin/pages/DatabaseExplorerPage").then(m => ({ default: m.DatabaseExplorerPage }))) },
];
