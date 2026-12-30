import { libraryKey } from "../../api/librarySession";
import type { PickedFile } from "../../components/discovery/LocationBrowser";
import type { RunFile } from "../../domain/processingRun";

const selectionKey = "osii:intake-files";
const folderKey = "osii:intake-folder";
const selectionLimit = 10_000;

export type IntakeFolder = { path: string; collectionName: string };

export function restoreIntakeFolder(): IntakeFolder | null {
  try {
    const folder = JSON.parse(localStorage.getItem(libraryKey(folderKey)) || "null");
    return typeof folder?.path === "string" && typeof folder.collectionName === "string" ? folder : null;
  } catch { return null; }
}

export function saveIntakeFolder(folder: IntakeFolder | null) {
  if (folder) localStorage.setItem(libraryKey(folderKey), JSON.stringify(folder));
  else localStorage.removeItem(libraryKey(folderKey));
}

export function restoreIntakeFiles(): PickedFile[] {
  try {
    const files = JSON.parse(localStorage.getItem(libraryKey(selectionKey)) || "[]");
    return Array.isArray(files) ? files.filter(file => typeof file?.path === "string" && typeof file?.name === "string").slice(0, selectionLimit) : [];
  } catch { return []; }
}

export function saveIntakeFiles(files: PickedFile[]) {
  localStorage.setItem(libraryKey(selectionKey), JSON.stringify(files));
}

export function stageRunFiles(items: Pick<RunFile, "path" | "display">[]) {
  const selection = new Map(restoreIntakeFiles().map(file => [file.path, file]));
  for (const item of items) {
    if (!item.path || selection.has(item.path)) continue;
    selection.set(item.path, { path: item.path, name: item.path.split(/[\\/]/).pop() || item.display, size_bytes: null });
  }
  if (selection.size > selectionLimit) {
    throw new Error("The selection is limited to 10,000 files. Queue a smaller set from an individual run.");
  }
  saveIntakeFiles([...selection.values()]);
  saveIntakeFolder(null);
}
