import { apiJson, ApiError } from "./client";
import { libraryId, pinLibrary } from "./librarySession";

export type LibraryStyle = { emoji: string; color: string };
export type Library = LibraryStyle & { id: string; name: string; path: string; files: number | null };
export type Libraries = { active: string; items: Library[] };
export const librariesKey = ["local-libraries"] as const;
export const switchEvent = "osii:active-library";

export async function listLibraries() {
  try {
    const data = await apiJson<Libraries>("/api/libraries");
    if (!libraryId()) pinLibrary(data.active);
    return data;
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

export const addLibrary = (name: string, path: string, style: LibraryStyle) =>
  apiJson<{ id: string }>("/api/libraries", { method: "POST", json: { name, path, ...style } });

export const editLibrary = (id: string, name: string, style: LibraryStyle) =>
  apiJson(`/api/libraries/${encodeURIComponent(id)}`, { method: "PATCH", json: { name, ...style } });

export async function openLibrary(id: string, destination: "/intake" | "/intake/advanced") {
  await apiJson(`/api/libraries/${encodeURIComponent(id)}/open`, { method: "POST" });
  try { localStorage.setItem(switchEvent, id); } catch { /* Stale requests are still refused. */ }
  window.location.assign(destination);
}
