import { apiJson } from "../../api/client";
import { libraryKey } from "../../api/librarySession";
import type { ScopeDescribeRequest } from "../../api/types";

export type SourceKind = ScopeDescribeRequest["scope_type"] | "scan" | "selection";
export type SourceKey = { kind: SourceKind; id: string };
export type Source = SourceKey & {
  label: string; path?: string; description?: string; count?: number; status?: string;
};
export type QuestionSource = { collection?: string; scan?: string; file?: string; folder?: string; selection?: string };

export const librarySource: Source = { kind: "root", id: "all", label: "Processed library" };
export const sourceNames = {
  root: "Library", object: "File", folder: "Folder", collection: "Collection", scan: "Scan", selection: "Selected files",
};
export const keyOf = (source: SourceKey) => source.kind + ":" + source.id;
export function scopeKey(scope: ScopeDescribeRequest): SourceKey {
  switch (scope.scope_type) {
    case "object": return { kind: "object", id: scope.file_id };
    case "folder": return { kind: "folder", id: scope.folder_id };
    case "collection": return { kind: "collection", id: scope.collection_id };
    case "root": return "selection" in scope && typeof scope.selection === "string" ?
      { kind: "selection", id: scope.selection } : librarySource;
  }
}
export function asScope({ kind, id }: SourceKey): ScopeDescribeRequest {
  switch (kind) {
    case "object": return { scope_type: kind, file_id: id };
    case "folder": return { scope_type: kind, folder_id: id };
    case "collection": return { scope_type: kind, collection_id: id };
    case "root": return { scope_type: kind };
    default: throw new Error("This tool needs a saved source.");
  }
}
export function questionSource({ kind, id }: SourceKey): QuestionSource {
  return kind === "root" ? {} : { [kind === "object" ? "file" : kind]: id };
}
export const askParams = (scope: QuestionSource) =>
  new URLSearchParams(Object.keys(scope).length ? scope : { library: "all" });
export const askPath = (source: SourceKey) => "/tools/ask?" + askParams(questionSource(source));

export function fromSearch(params: URLSearchParams): SourceKey | null {
  const choices = ["file", "folder", "collection", "scan", "selection", "library"].filter(key => params.has(key));
  const type = params.get("scope_type") ?? params.get("scope");
  const ids = ["file_id", "folder_id", "collection_id", "id"].filter(key => params.has(key));
  if (type != null || ids.length) {
    if (choices.length || ids.length > 1 || params.getAll("scope_type").length + params.getAll("scope").length > 1) return null;
    if (type === "root" && !ids.length) return librarySource;
    const key = ids[0];
    if (!key || params.getAll(key).length !== 1) return null;
    const kind = type ?? (key === "file_id" ? "object" : key.replace("_id", ""));
    if (kind !== "object" && kind !== "folder" && kind !== "collection") return null;
    if (key !== "id" && key !== (kind === "object" ? "file_id" : kind + "_id")) return null;
    const id = params.get(key)?.trim();
    return id ? { kind, id } : null;
  }
  if (!choices.length) return librarySource;
  const [key] = choices;
  const id = params.get(key);
  if (choices.length > 1 || !id?.trim() || (key === "library" && id !== "all") || params.getAll(key).length !== 1) return null;
  return key === "library" ? librarySource : { kind: key === "file" ? "object" : key as SourceKind, id };
}

export function resolveSources(keys: SourceKey[], signal: AbortSignal) {
  return apiJson<{ items: Source[] }>("/api/scopes/sources/resolve", {
    method: "POST", json: { items: keys.map(({ kind, id }) => ({ kind, id })) }, signal,
  });
}
export const loadFiles = (id: string, signal: AbortSignal) =>
  apiJson<{ file_ids: string[] }>("/api/document-qa/selections/" + encodeURIComponent(id), { signal });
export async function fileSelection(fileIds: string[]): Promise<SourceKey> {
  const ids = [...new Set(fileIds)];
  if (ids.length === 1) return { kind: "object", id: ids[0] };
  const result = await apiJson<{ selection: string }>("/api/document-qa/selections", {
    method: "POST", json: { file_ids: ids },
  });
  return { kind: "selection", id: result.selection };
}

type Recent = SourceKey & { samples?: string[]; count?: number };
export function recentKeys(): Recent[] {
  try {
    const keys = JSON.parse(localStorage.getItem(libraryKey("recent-sources")) ?? "[]") as Recent[];
    return keys.filter(key => key.id && (["object", "folder", "collection"].includes(key.kind)
      || key.kind === "selection" && key.count && Array.isArray(key.samples) && key.samples.length <= 2)).slice(0, 8);
  } catch { return []; }
}
export function rememberSource({ kind, id }: SourceKey, ids?: string[]) {
  const group = kind === "selection" && ids?.length ? { count: ids.length, samples: ids.slice(0, 2) } : null;
  if (!id || (!group && !["object", "folder", "collection"].includes(kind))) return;
  const recent = [{ kind, id, ...group }, ...recentKeys().filter(key => key.kind !== kind || key.id !== id)];
  try { localStorage.setItem(libraryKey("recent-sources"), JSON.stringify(recent.slice(0, 8))); }
  catch { /* The catalog still works with local storage turned off. */ }
}

export async function resolveRecent(recent: Recent[], signal: AbortSignal): Promise<Source[]> {
  const keys = recent.flatMap(key => key.kind === "selection"
    ? (key.samples ?? []).map(id => ({ kind: "object" as const, id })) : [{ kind: key.kind, id: key.id }]);
  const { items } = await resolveSources(keys, signal);
  const byKey = new Map(items.map(item => [keyOf(item), item]));
  const rows: Source[] = [];
  for (const key of recent) {
    if (key.kind === "selection") {
      const files = key.samples?.map(id => byKey.get("object:" + id));
      if (files?.length && files.every(Boolean)) {
        rows.push({ ...key, label: files.map(file => file?.label).join(", ") + (key.count! > 2 ? "…" : ""),
          description: files.map(file => file?.path).join(" · ") });
      }
    } else {
      const item = byKey.get(keyOf(key));
      if (item) rows.push(item);
    }
  }
  return rows;
}
