import { ApiError, apiJson } from "../../api/client";
import type { Exchange } from "./answers";

export type FieldType = "string" | "number" | "boolean" | "date";
export type Field = { key: string; label: string; data_type: FieldType; instruction: string };
export type Rule = { field: string; operator: "equals" | "contains" | "at_most" | "at_least" | "is_empty"; value: string };
export type Tool =
  | { kind: "extract"; title: string; fields: Field[] }
  | { kind: "filter"; title: string; query: string; rules: Rule[]; match: "all" | "any"; label: string }
  | { kind: "summarize"; title: string; instruction: string };
export type ToolKind = Tool["kind"];

export const toolLabels: Record<ToolKind, string> = {
  extract: "Extract fields from reports",
  filter: "Search and filter rows",
  summarize: "Summarize matching rows",
};

export function starter(kind: ToolKind): Tool {
  const title = toolLabels[kind];
  if (kind === "extract") {
    return { kind, title, fields: [
      { key: "author", label: "Author", data_type: "string", instruction: "The person or organization credited with writing the report." },
      { key: "title", label: "Report title", data_type: "string", instruction: "The title as it appears in the report." },
      { key: "lesson", label: "Lesson learned", data_type: "string", instruction: "The main lesson the report explicitly identifies, in one sentence." },
    ] };
  }
  if (kind === "filter") return { kind, title, query: "", rules: [], match: "all", label: "" };
  return { kind, title, instruction: "Summarize the most useful findings and identify themes that recur across reports." };
}

export type Target = { alias: string; model: string; destination: string; remote: boolean; fingerprint: string };
export type Catalog = { models: Target[]; default: string | null; library: string;
  example?: { document: string; collection: string } | null };
export type Column = { key: string; label: string; data_type: string; description?: string | null };
export type SavedTable = { filename: string; title: string; revision: string; columns: Column[] };
export type Kept = { filename: string; collection_id: string; run_id: string };
export type Evidence = {
  file_id: string;
  char_start: number;
  char_end: number;
  page?: number | null;
  segment_id?: string | null;
  source_origin: { representation_id: string; text_sha256: string };
};
export type Cell = string | number | boolean | null;
export type Row = Partial<Record<string, Cell | Record<string, Evidence>>> & { _evidence?: Record<string, Evidence> };
export type Result =
  | { artifact_type: "table"; title: string; columns: Column[]; rows: Row[] }
  | { artifact_type: "wiki_markdown"; title: string; markdown: string };
export type Run = {
  run_id: string;
  status: string;
  result: Result | null;
  error: string | null;
  progress: { completed: number; documents: number } | null;
  kept: Kept | null;
};
export type Attempt = { runId: string; sample: boolean };
type CardSettings = {
  tool: Tool;
  collection: string;
  model: string;
  source: string;
  sourceCard?: string;
};
export type Card = CardSettings & {
  id: string;
  attempt?: Attempt;
  kept?: Kept;
  keptSettings?: CardSettings;
};
export type Turn = { who: "user" | "assistant"; text: string };
export type Dashboard = {
  id: string;
  name: string;
  turns: Turn[];
  cards: Card[];
  collection?: string;
  table?: string;
  answers?: Exchange[];
  exampleLayout?: { category: string; tableFirst: boolean };
};
export type Preferences = { dashboards: Dashboard[]; active: string };

export function newCard(tool: Tool, collection = "", model = ""): Card {
  return { id: crypto.randomUUID(), tool, collection, model, source: "" };
}

export function tableInput(card: Card, preceding: Card[]) {
  if (card.sourceCard) {
    const parent = preceding.find(item => item.id === card.sourceCard && item.collection === card.collection);
    return { filename: parent?.kept?.collection_id === card.collection ? parent?.kept?.filename ?? "" : "",
      cardId: parent?.id, waitingFor: parent?.tool.title };
  }
  const eligible = preceding.filter(item => item.collection === card.collection
    && item.kept?.collection_id === card.collection && item.kept.filename.startsWith("table--"));
  const prior = card.source
    ? eligible.find(item => item.kept?.filename === card.source)
    : eligible[eligible.length - 1];
  return { filename: card.source || prior?.kept?.filename || "", cardId: prior?.id };
}

export function evidenceHref(source: Evidence) {
  const params = new URLSearchParams({
    char_start: String(source.char_start), char_end: String(source.char_end),
    extraction_id: source.source_origin.representation_id, text_sha256: source.source_origin.text_sha256,
    report_source: "S1",
  });
  if (source.page != null) params.set("page", String(source.page));
  if (source.segment_id) params.set("segment_id", source.segment_id);
  return `/files/${encodeURIComponent(source.file_id)}?${params}`;
}

type ToolRequest = {
  collection_id: string;
  tool: Tool;
  model: string | null;
  source_table: string | null;
  sample: boolean;
};
export type Review = {
  fingerprint: string;
  connection: Target | null;
  calls: number;
  documents: number;
  sample: boolean;
  inputs: { document: string; characters: number; passages: number }[];
  summary_rows: { document: string; fields: { field: string; value: Cell; quote: string; evidence_id: string }[] }[];
  stale_rows: number;
  missing_text: number;
  matched_rows: number | null;
};

const base = "/api/dashboard-builder";
export const loadCatalog = () => apiJson<Catalog>(`${base}/models`);
export const loadWorkspace = () => apiJson<Preferences | null>(`${base}/workspace`);
export const saveWorkspace = (workspace: Preferences) =>
  apiJson<{saved: boolean}>(`${base}/workspace`, {method: "PUT", json: workspace});
export const loadTables = (collection: string, signal?: AbortSignal) =>
  apiJson<SavedTable[]>(`${base}/tables?collection_id=${encodeURIComponent(collection)}`, { signal });
export const draftTool = (model: Target, message: string, recent: Tool[], confirmed: boolean) =>
  apiJson<{ message: string; tool: Tool | null }>(`${base}/draft`, { method: "POST", json: {
    model: model.alias, connection: model.fingerprint, message, recent_tools: recent, confirmed,
  } });
export const prepareTool = (request: ToolRequest) =>
  apiJson<Review>(`${base}/prepare`, { method: "POST", json: request });
export const runTool = (request: ToolRequest, review: Review, confirmed: boolean) =>
  apiJson<{ run_id: string }>(`${base}/runs`, { method: "POST", json: {
    ...request, prepared: review.fingerprint, confirmed,
  } });
export const loadRun = (id: string, signal?: AbortSignal) =>
  apiJson<Run>(`${base}/runs/${id}`, { signal });
export const cancelRun = (id: string) => apiJson(`${base}/runs/${id}/cancel`, { method: "POST" });
export const keepRun = (id: string) => apiJson<Kept>(`${base}/runs/${id}/keep`, { method: "POST" });
export const activeStatus = (status: string) =>
  ["queued", "running", "pausing", "paused", "cancelling"].includes(status);

export function errorMessage(error: unknown) {
  if (error instanceof ApiError && error.data && typeof error.data === "object" && "detail" in error.data) {
    const issues = error.data.detail;
    if (Array.isArray(issues)) {
      const message = issues.find(issue => typeof issue?.msg === "string")?.msg;
      if (message) return message.replace(/^Value error, /, "");
    }
  }
  return error instanceof Error ? error.message : "The request could not be completed.";
}
