import { apiJson } from "./client";

export type DocumentRow = {
  file_id: string; filename: string; source_relpath: string; status: string;
  alternate_readers?: string[]; page_ocr_count?: number;
  extractor: string | null; primary_id: string | null; text_chars: number | null; text_versions: number; edited: number;
  summary_origin: string | null; summary_processor: string | null; summary_model: string | null;
  products: number; revisions: number; indexes: number; chunks: number; runs: number; failures: number;
  unlinked: number; changed_inputs: number; flagged: string;
};
type Snapshot = { as_of: string; warnings: string[] };
type Index = { index_id: string; model: string; provider: string; compatible: number; readable: number };
type Evidence = {
  created_at: string | null; processor: string | null; version: string | null; model: string | null;
  run_id: string | null; linked: number; method: string | null;
};
export type Lineage = Snapshot & {
  document: DocumentRow;
  text: (Evidence & { variant_id: string; is_primary: number; text_chars: number | null; status: string; text_sha256: string | null })[];
  products: (Evidence & { path: string; product: string; title: string | null; operation: string | null; model_source: string | null; revision_id: string; is_current: number; active: number;
    origin: string; parent: string | null; input_state: string; input_id: string | null; input_sha256: string | null;
    needs_review: number; commit_id: string | null })[];
  embeddings: (Index & { chunks: number | null; truncated: number | null; input_id: string | null; representation: string | null })[];
  runs: { run_id: string; started_at: string; finished_at: string | null; workflow: string; status: string;
    extractor: string | null; synthesizer: string | null; enricher: string | null; model: string | null;
    steps: string; embedding_status: string | null; plan_id: string | null; extraction_id: string | null; text_sha256: string | null }[];
};
export type Filters = { search: string; state: string; method: string; index: string; sort: string; desc: string };
type Page = Snapshot & {
  overview?: Record<string, number>;
  rows: DocumentRow[]; total: number; methods: string[]; products: string[]; indexes: Index[];
  next: number | null; previous: number | null; selection_limit: number;
};

const base = "/api/admin/database/";
export const documents = (filters: Filters, offset: number, signal: AbortSignal) =>
  apiJson<Page>(base + "documents?" + new URLSearchParams({ ...filters, offset: String(offset) }), { signal, cache: "no-store" });
export const selectMatching = (filters: Filters, selection: string) =>
  apiJson<{ file_ids: string[] }>(base + "documents?" + new URLSearchParams({ ...filters, selection }), { cache: "no-store" });
export const lineage = (id: string, signal: AbortSignal) =>
  apiJson<Lineage>(base + "lineage/" + encodeURIComponent(id), { signal, cache: "no-store" });
export const refreshSnapshot = () => apiJson<Page>(base + "documents?refresh=true", { cache: "no-store" });
