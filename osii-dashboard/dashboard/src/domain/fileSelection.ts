export type PickedFile = {
  path: string;
  name: string;
  size_bytes: number | null;
  mime?: string | null;
};

function pathKey(path: string) {
  // Preserve distinct names on case-sensitive volumes. Normalize Windows drive and UNC paths.
  return /^(?:[a-z]:[\\/]|[\\/]{2})/i.test(path) ? path.replace(/\\/g, "/").toLowerCase() : path;
}

// The API also checks the resolved path, including any symbolic links.
export function insideLibrary(path: string, root: string) {
  const folder = pathKey(root).replace(/\/+$/, "");
  const candidate = pathKey(path);
  return !candidate.split("/").includes("..") && (candidate === folder || candidate.startsWith(`${folder}/`));
}

export const outsideLibraryMessage = "Choose a location inside the open library. To work with a different folder, open or add a library in Libraries.";

export function mergePickedFiles(previous: PickedFile[], additions: PickedFile[]) {
  const selected = new Map(previous.map(file => [pathKey(file.path), file]));
  for (const file of additions) selected.set(pathKey(file.path), file);
  const files = Array.from(selected.values());
  const bytes = files.reduce((sum, file) => sum + (file.size_bytes ?? 0), 0);
  if (files.length > 10_000 || bytes > 1024 ** 3) {
    throw new Error("This would exceed 10,000 files or 1 GiB. Your previous selection is unchanged.");
  }
  return files;
}
