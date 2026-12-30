import type { LibraryFlow } from "./libraryProducts";

export const READ_WIKIS_PATH = "/tools/wikis";
export const CREATE_WIKI_PATH = "/tools/wiki";
export const DASHBOARD_BUILDER_PATH = "/tools/dashboard";

export type ToolAvailability = { enabled: boolean; reason: string };
export type WorkbenchHome = {
  setup: { visible: boolean };
  document_qa?: boolean;
  scans?: { id: string; created_at: string; status: string; files: number | null }[];
  documents: number;
  text_documents: number;
  indexed_documents: number;
  tools: Record<string, ToolAvailability>;
};

// Data only: consumed by local routing, hosted adapters, tiles, and navigation.
export const ocrWorkbench = {
  id: "ocr", path: "/tools/ocr", label: "OCR Workbench", illustration: "🔠", icon: "ocr",
  description: "Read scanned PDFs or images and correct saved text.",
  scope: "One file",
  input: "source",
  flow: { reads: ["source", "text"], writes: ["text", "artifacts"] },
} as const satisfies DocumentTool;

type DocumentTool = {
  id: string;
  path: string;
  label: string;
  illustration: string;
  icon: string;
  description: string;
  scope: string;
  input: "source" | "library";
  flow: LibraryFlow;
};

// Keep the API readiness key "browse" for both ways of viewing files.
export const primaryTools = [
  { id: "browse", path: "/files", label: "Files", illustration: "📂", icon: "folder", description: "View all files or explore the folder tree.",
    scope: "Library files", input: "library", flow: { reads: ["metadata"], writes: [] } },
  { id: "ask", path: "/tools/ask", label: "Document Q&A", illustration: "💡", icon: "ask",
    description: "Ask questions and explore the evidence in files, tables and charts.",
    scope: "Library, folder, collection, file, selection or scan", input: "library", flow: { reads: ["metadata", "text", "index", "artifacts"], writes: ["artifacts"] } },
] as const satisfies readonly DocumentTool[];

export const toolboxTools = [
  { id: "search", path: "/search", label: "Search", illustration: "🔎", icon: "search", description: "Find relevant passages.",
    scope: "Library, folder, collection, or file", input: "library", flow: { reads: ["text", "index"], writes: [] } },
  { id: "chat", path: "/chat", label: "Chat", illustration: "💬", icon: "chat", description: "Ask questions grounded in your documents.",
    scope: "Library, folder, collection, or file", input: "library", flow: { reads: ["text", "index"], writes: [] } },
  { id: "research", path: "/research", label: "Create a Report", illustration: "📝", icon: "report", description: "Draft and export a cited report.",
    scope: "Library, collection or file", input: "library", flow: { reads: ["text"], writes: [] } },
  { id: "wiki", path: READ_WIKIS_PATH, label: "Wikis", illustration: "📖", icon: "wiki", description: "Read, edit, and create wikis from your documents.",
    scope: "Library, folder, collection, or file", input: "library", flow: { reads: ["text", "artifacts"], writes: ["artifacts"] } },
  { id: "overview", path: "/library-overview", label: "Analyze Library", illustration: "📊", icon: "insights", description: "Review what your library contains.",
    scope: "Library", input: "library", flow: { reads: ["metadata", "artifacts", "index"], writes: [] } },
  { id: "create-collections", path: "/tools/collections", label: "Collection Builder", illustration: "🗂️", icon: "collections", description: "Group documents by folder, selection, or topic.",
    scope: "Library", input: "library", flow: { reads: ["metadata", "index"], writes: ["collections"] } },
  { id: "topics", path: "/topics", label: "Explore Topics", illustration: "🗺️", icon: "topics", description: "Explore related documents on a topic map.",
    scope: "Library, folder, or collection", input: "library", flow: { reads: ["index", "metadata"], writes: ["collections"] } },
  ocrWorkbench,
] as const satisfies readonly DocumentTool[];

export const documentTools = [...primaryTools, ...toolboxTools] as const;
const [files, ask] = primaryTools;

export const workbenchNavigation = [
  { id: "home", path: "/", label: "Home", group: "home", icon: "home" },
  { ...files, id: "files", group: "documents", icon: "files" },
  { ...ask, group: "documents" },
  { id: "browse", path: "/browse", label: "Files", group: "documents", icon: "folder", navigation: false },
  { id: "collections", path: "/collections", label: "Collections", group: "documents", icon: "collections" },
  ...toolboxTools.map(tool => ({ ...tool, group: "tools" as const })),
] as const;
