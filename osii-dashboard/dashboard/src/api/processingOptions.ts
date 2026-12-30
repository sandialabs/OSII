import { apiJson } from "./client";
import type { ScopeDescribeRequest } from "./types";

export type Target = { label: string; scope?: ScopeDescribeRequest; fileIds?: string[]; folder?: string };
type Bindings = Record<string, string>;
export type Method = {
  id: string; label: string; kind: "enricher" | "synthesizer" | "extractor"; output: string;
  requirements: Bindings; bindings: Bindings; error?: string;
};
export type Catalog = {
  methods: Method[];
  models: { id: string; label: string; capabilities: string[] }[];
  recent: { id: string; title: string; source: string; created: string; trial?: string; remainder?: string }[];
};
export type Run = {
  id: string; status: string; failed: number; total: number; completed: number; error?: string;
  examples: { file_id: string; display: string; status: string; before?: string; after?: string;
    previous?: string; error?: string; note?: string }[];
};
export const modes = {
  missing: "Missing only",
  refresh: "Missing or outdated",
  different: "Also include other models or settings",
  all: "All eligible files, including current results",
};
export type Mode = keyof typeof modes;
export type Plan = {
  id: string; title: string; source: string; kind: Method["kind"]; output: string; method: string;
  samples: Partial<Record<Mode, string[]>>; counts: Record<string, number>; previous: [string, number][]; mode?: Mode;
  targets: Record<string, { alias: string; model?: string; endpoint_type?: string }>;
  trial?: Run; remainder?: Run;
};
export function countFor(counts: Plan["counts"], mode: Mode) {
  const keys = ["missing", "stale", "different", "current"];
  const limit = { missing: 1, refresh: 2, different: 3, all: 4 }[mode];
  return keys.slice(0, limit).reduce((sum, key) => sum + (counts[key] || 0), 0);
}

const path = "/api/scopes/processing-options";
export const catalog = (signal: AbortSignal) => apiJson<Catalog>(path, { signal });
export const getPlan = (id: string, signal: AbortSignal) => apiJson<Plan>(path + "/" + encodeURIComponent(id), { signal });
export const preparePlan = (id: string, signal: AbortSignal) =>
  apiJson<Plan>(path + "/" + encodeURIComponent(id) + "/prepare", { method: "POST", signal });
export const createPlan = (target: Target, method: string, bindings: Bindings) =>
  apiJson<Plan>(path, { method: "POST", json: {
    scope: target.scope ?? { scope_type: "root" }, label: target.label,
    file_ids: target.fileIds, folder: target.folder, method, bindings,
  } });
export const queuePlan = (id: string, mode: Mode, trial: boolean) =>
  apiJson<Plan>(path + "/" + encodeURIComponent(id) + "/queue", { method: "POST", json: { mode, trial } });
