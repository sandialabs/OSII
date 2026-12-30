import { apiJson } from "../../api/client";
import type { Target } from "./dashboard";

export type View = "bar" | "line" | "diagram" | "table";
type Source = { label: string; href: string; quote: string };
export type EvidenceRow = { cells: string[]; source?: Source; sources?: Record<string, Source> };
export type Point = { label: string; value: number; note: string; source?: Source };
export type Plot = {
  kind: "bar" | "line";
  title: string;
  measure: string;
  points: Point[];
  note: string;
};
export type Panel = (
  | Plot
  | { kind: "diagram"; title: string; items: EvidenceRow[] }
  | { kind: "table"; title: string; columns: string[]; rows: EvidenceRow[] }
) & { id?: string };
export const panelId = (panel: Panel) => panel.id ?? panel.kind;
export type Answer = {
  title: string;
  takeaway: string;
  panels: Panel[];
  notes: string[];
  coverage: string;
};
export type Question = {
  collection_id: string;
  model: string;
  question: string;
  table: string | null;
  documents_only?: boolean;
  previous: string[];
  focus?: View;
  panel?: string;
};
export type Exchange = {
  id: string;
  question: Question;
  hidden: string[];
  kept: string[];
  response?: string;
  redoOf?: { id: string; view: View; panel?: string };
};
export type AnswerReview = {
  fingerprint: string;
  connection: Target;
  sources: { filename: string; excerpt: string }[];
  table: { title: string; fields: { label: string; key: string }[]; sample_rows: Record<string, unknown>[] } | null;
  document_count: number;
  call_budget: number;
};

const base = "/api/dashboard-builder";
export const loadAnswerTables = (id: string, signal?: AbortSignal) =>
  apiJson<{ filename: string; title: string }[]>(`${base}/answer-tables?collection_id=${encodeURIComponent(id)}`, { signal });
export const prepareAnswer = (question: Question) => apiJson<AnswerReview>(`${base}/answers/prepare`, { method: "POST", json: question });
export const askDashboard = (question: Question, review: AnswerReview, confirmed: boolean) =>
  apiJson<{ run_id: string }>(`${base}/answers`, { method: "POST", json: { ...question, prepared: review.fingerprint, confirmed } });
export const loadAnswer = (id: string, signal?: AbortSignal) =>
  apiJson<{ status: string; error: string | null; result: Answer | null; question?: Question | null }>(`${base}/runs/${id}`, { signal });
