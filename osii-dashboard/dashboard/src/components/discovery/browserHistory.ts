import { libraryId } from "../../api/librarySession";
import type { SourceKey } from "./sources";

// Browser-only history stays on this device. Page through small records and
// load an archived Q&A answer only when someone opens that specific question.
export type BrowserItem = {
  id: string; updated: string; title: string; source?: SourceKey; detail?: string; to?: string;
  conversation?: string; fingerprint?: string;
};
export type Cursor = [string, string];
let connection: Promise<IDBDatabase> | undefined;
function database() {
  if (!connection) {
    connection = new Promise<IDBDatabase>((resolve, reject) => {
      const request = indexedDB.open("osii-browser-history", 1);
      request.onupgradeneeded = () => {
        const records = request.result.createObjectStore("records", { keyPath: ["library", "tool", "id"] });
        records.createIndex("recent", ["library", "tool", "updated", "id"]);
        records.createIndex("conversation", ["library", "tool", "conversation"]);
        request.result.createObjectStore("answers");
      };
      request.onerror = () => reject(request.error);
      request.onsuccess = () => resolve(request.result);
    });
    connection.catch(() => { connection = undefined; });
  }
  return connection;
}

function scope(tool: string) {
  const id = libraryId();
  if (!id) throw new Error("Choose a local library.");
  return [id, tool];
}

export async function browserPage(tool: string, before?: Cursor) {
  const prefix = scope(tool);
  const db = await database();
  return new Promise<{ items: BrowserItem[]; next?: Cursor }>((resolve, reject) => {
    const index = db.transaction("records").objectStore("records").index("recent");
    const range = IDBKeyRange.bound(prefix, [...prefix, ...(before ?? [[]])], false, true);
    const request = index.openCursor(range, "prev");
    const items: BrowserItem[] = [];
    request.onerror = () => reject(request.error);
    request.onsuccess = () => {
      const cursor = request.result;
      if (!cursor) return resolve({ items });
      if (items.length === 40) {
        const last = items[items.length - 1];
        return resolve({ items, next: [last.updated, last.id] });
      }
      items.push(cursor.value);
      cursor.continue();
    };
  });
}

async function change(apply: (rows: IDBObjectStore, answers: IDBObjectStore) => void) {
  const db = await database();
  return new Promise<void>((resolve, reject) => {
    const tx = db.transaction(["records", "answers"], "readwrite");
    tx.oncomplete = () => resolve();
    tx.onabort = () => reject(tx.error ?? new Error("Browser storage unavailable."));
    apply(tx.objectStore("records"), tx.objectStore("answers"));
  });
}

export function saveBrowserItem(tool: string, item: BrowserItem, answer?: unknown) {
  const [library] = scope(tool);
  return change((rows, answers) => {
    rows.put({ ...item, library, tool });
    if (answer !== undefined) answers.put(answer, [library, tool, item.id]);
  });
}

export function removeBrowserItem(tool: string, id: string) {
  const key = [...scope(tool), id];
  return change((rows, answers) => { rows.delete(key); answers.delete(key); });
}

export function clearArchivedQuestions(conversation: string) {
  const key = [...scope("ask"), conversation];
  return change((rows, answers) => {
    const request = rows.index("conversation").openKeyCursor(key);
    request.onsuccess = () => {
      const cursor = request.result;
      if (!cursor) return;
      rows.delete(cursor.primaryKey);
      answers.delete(cursor.primaryKey);
      cursor.continue();
    };
  });
}

export async function archivedAnswer<T>(id: string) {
  const key = [...scope("ask"), id];
  const db = await database();
  return new Promise<T>((resolve, reject) => {
    const request = db.transaction("answers").objectStore("answers").get(key);
    request.onsuccess = () => request.result ? resolve(request.result) : reject(new Error("Question no longer available."));
    request.onerror = () => reject(request.error);
  });
}
