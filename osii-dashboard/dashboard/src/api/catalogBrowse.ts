import { apiJson } from "./client";

export type BrowseSort = "name-asc" | "name-desc" | "modified-desc" | "size-desc";

type BrowseFolder = { kind: "folder"; name: string; path: string };
export type BrowseFile = {
  kind: "file";
  name: string;
  path: string;
  file_id: string;
  mime: string | null;
  size_bytes: number | null;
  mtime_utc: string | null;
};
export type BrowseEntry = BrowseFolder | BrowseFile;

export function browseCatalog(path: string, { query = "", sort = "name-asc", offset = 0, libraryId, signal, includeSystem = false }: {
  query?: string; sort?: BrowseSort; offset?: number; libraryId?: string; signal?: AbortSignal; includeSystem?: boolean;
} = {}) {
  const params = new URLSearchParams({ path, query, sort, offset: String(offset) });
  params.set("include_system", String(includeSystem));
  if (libraryId) params.set("library", libraryId);
  return apiJson<{ path: string; items: BrowseEntry[]; has_more: boolean; source_name: string; details_path?: string }>(
    `/api/catalog/browse?${params}`, { signal },
  );
}


export type BrowseLibrary = { id: string; name: string; path: string; is_default: boolean };

export function listBrowseLibraries(signal?: AbortSignal) {
  return apiJson<{ items: BrowseLibrary[] }>("/api/catalog/libraries", { signal });
}

export function addBrowseLibrary(path: string) {
  return apiJson<BrowseLibrary>("/api/catalog/libraries", { method: "POST", json: { path } });
}

export function renameBrowseLibrary(id: string, name: string) {
  return apiJson<BrowseLibrary>(`/api/catalog/libraries/${encodeURIComponent(id)}`, { method: "PATCH", json: { name } });
}

export function removeBrowseLibrary(id: string) {
  return apiJson<{ removed: string }>(`/api/catalog/libraries/${encodeURIComponent(id)}`, { method: "DELETE" });
}
