import { QuestionAnswerOutlined, HomeOutlined, FolderOutlined, SearchOutlined, ChatOutlined, CollectionsBookmarkOutlined, ArticleOutlined, InsightsOutlined, ScatterPlotOutlined, InsertDriveFileOutlined, DocumentScannerOutlined, AutoStoriesOutlined } from "@mui/icons-material";
import { workbenchNavigation } from "../../domain/workbench";
import type { NavigationItem } from "./WorkbenchLayout";
export const workbenchIcons = { ask: QuestionAnswerOutlined, home: HomeOutlined, files: InsertDriveFileOutlined, folder: FolderOutlined, search: SearchOutlined, chat: ChatOutlined, collections: CollectionsBookmarkOutlined, report: ArticleOutlined, insights: InsightsOutlined, topics: ScatterPlotOutlined, ocr: DocumentScannerOutlined, wiki: AutoStoriesOutlined };
export const sharedNavigation: readonly (NavigationItem & { path: string })[] = workbenchNavigation.map(item => ({ ...item, icon: workbenchIcons[item.icon] }));
