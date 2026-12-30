// A page is pinned to one library. Switching replaces the entire query cache and router.
let selected: string | undefined;
export function pinLibrary(id?: string) { selected = id; }
export function libraryId() { return selected; }
export function libraryKey(key: string) {
  return selected && selected !== "default" ? `${key}:${selected}` : key;
}
