import { askParams, type QuestionSource } from "../../components/discovery/sources";
import { apiJson } from "../../api/client";
import type { ScannedFile } from "../../api/queue";

// Bound the wait in the browser. Aborting the response cannot undo a submission.
async function request<T>(path: string, seconds: number, signal?: AbortSignal, json?: Record<string, unknown>) {
  const controller = new AbortController();
  const abort = () => controller.abort();
  if (signal?.aborted) abort();
  signal?.addEventListener("abort", abort, { once: true });
  const timer = setTimeout(abort, seconds * 1000);
  try {
    return await apiJson<T>(path, { signal: controller.signal, ...(json && { method: "POST", json }) });
  } catch (error) {
    if (controller.signal.aborted && !signal?.aborted) {
      throw new Error("OSII did not respond within " + seconds + " seconds.");
    }
    throw error;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", abort);
  }
}

export type Model = {
  alias: string; name: string; host: string; model: string; fingerprint: string; remote: boolean;
};
export type Scope = QuestionSource;
export type Step = {
  title: string; query: string; suffix: string; action: "files" | "passages" | "group" | "prepare_queue" | "analysis";
  group: "type" | "year" | "folder"; metric: "bytes" | "count"; view: "table" | "bars"; order: string;
};
type FileRow = (ScannedFile | Omit<ScannedFile, "id" | "created_ms"> & { file_id: string }) & { ref?: string };
type Group = { label: string; size: number | null; n: number; ref?: string };
type Passage = { filename: string; folder?: string; file_id: string; page?: number; char_start: number; char_end: number; snippet: string; ref: string };
export type Panel = {
  offer?: Offer; run_id?: string; step: Step; rows: (FileRow | Group | Passage)[]; more: boolean;
  total_files?: number; total_bytes?: number; metadata_only?: number;
  files_with_evidence?: number; partial_coverage?: boolean;
};
export type Turn = { question: string; answer: string; panels: Panel[]; warning?: string; model: string };
export const models = () => request<{ models: Model[] }>("/api/document-qa/models", 20);
export const preview = (scope: Scope, signal: AbortSignal) =>
  request<Panel[]>("/api/document-qa/preview?" + new URLSearchParams(scope), 30, signal);
export type AnswerMode = "quick" | "comprehensive" | "chart";
export const ask = (question: string, scope: Scope, model: Model, confirmed: boolean, turns: Turn[], signal: AbortSignal, mode: AnswerMode = "quick") =>
  request<Omit<Turn, "question">>("/api/document-qa", 240, signal, {
    question, whole_scope: mode === "chart", comprehensive: mode === "comprehensive", ...scope, alias: model.alias, fingerprint: model.fingerprint, confirmed,
    previous: mode === "comprehensive" ? [] : turns.slice(-2).flatMap(t => [t.question, t.answer.slice(0, 1600)]),
  });

export type Study = { kind: "roles" | "figures" | "themes"; subjects: string[] };
export type Offer = { membership: string; documents: number } & (
  { study: Study } | { study: { kind: "question" }; characters: number; missing: number; sections: number; combine_calls: number }
);
export type ReviewFilter = { offset: number; outcome: string; query: string };
export type Citation = {
  ref: string; observation: string; quote: string; char_start: number; char_end: number; page?: number;
};
type Outcome = "found" | "none" | "pending" | "missing" | "failed";
export type Review = Record<Outcome, number> & {
  model: string; examined: number; answer?: string; matched: number; limit: number;
  citations: (Citation & { file_id: string; filename: string })[];
  documents: { file_id: string; filename: string; outcome: Outcome; full_chars: number;
    checked: number; completed: number; sections: number; findings: Citation[] }[];
};
export type Evidence = {
  file_id: string; page?: number; char_start: number; char_end: number; document: string;
  value: string; kind: string; period: string; year?: string; quote: string; excerpt: string;
};
export type Findings = {
  study: Study; question: string; model: string; accepted: number; candidates: number;
  matched_documents: number; candidate_documents: number;
  vocabulary: { label: string; terms: string[] }[]; periods: Record<string, number>;
  groups: { value: string; distinct: number; group?: string; share?: number }[];
  rows: Evidence[];
};
export type AnalysisData = {
  run_id: string; question: string; status: string; error?: string;
  coverage: { completed_batches: number; map_batches: number; documents: number; documents_with_text: number; completed_documents: number;
    processed_characters: number; text_characters: number; documents_without_text: number };
  progress?: { phase: string; completed: number; total: number };
  result?: Findings; review?: Review;
};

export function analysisLink(key: string, scope: Scope) {
  const params = askParams(scope);
  params.set("analysis", key);
  return "/tools/ask?" + params;
}

export function submitAnalysis(question: string, scope: Scope, model: Model, confirmed: boolean, offer: Offer) {
  return request<{ run_id: string }>("/api/document-qa/analysis", 120, undefined, {
    question, ...scope, alias: model.alias, fingerprint: model.fingerprint, confirmed,
    study: offer.study, membership: offer.membership, approved: true,
  });
}

export function getAnalysis(key: string, scope: Scope, signal: AbortSignal, page: ReviewFilter) {
  const params = new URLSearchParams(scope);
  if (page.offset) params.set("offset", String(page.offset));
  if (page.outcome) params.set("outcome", page.outcome);
  if (page.query) params.set("query", page.query);
  return request<AnalysisData>("/api/document-qa/analysis/" + encodeURIComponent(key) + "?" + params, 20, signal);
}

export async function downloadCoverage(id: string, scope: Scope) {
  const csv = await request<string>("/api/document-qa/analysis/" + encodeURIComponent(id) +
    "/coverage.csv?" + new URLSearchParams(scope), 60);
  const url = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "coverage-" + id + ".csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function savedAnalyses(scope: Scope, signal: AbortSignal) {
  return request<{ items: { id: string; question: string }[] }>(
    "/api/document-qa/analyses?" + new URLSearchParams(scope), 20, signal);
}
